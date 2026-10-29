using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Bank.Infrastructure;
using BankBackend.Data;
using BankBackend.DTOs;
using BankBackend.Interfaces;
using BankBackend.Models;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Storage;

namespace BankBackend.Services;

public class TransferService(BankDbContext context) : ITransferService
{
    public Task<TransferSonucDto> ParaTransferiYapAsync(TransferDto request) =>
        ExecuteAsync(request, null, null, true, CancellationToken.None);

    public async Task<TransferSonucDto> ExecuteAsync(TransferDto request, Guid? operationId,
        int? customerId, bool isAdmin, CancellationToken cancellationToken = default)
    {
        using var activity = ServiceTelemetry.Activities.StartActivity("accounts.atomic-transfer");
        static TransferSonucDto Reject(string message, int code = 400) =>
            new() { Basarili = false, Mesaj = message, StatusCode = code };
        if (request.GonderenId <= 0 || request.AliciId <= 0 || request.GonderenId == request.AliciId)
            return Reject("Farklı ve geçerli iki hesap seçin.");
        if (request.Miktar <= 0 || request.Miktar >= 1000000 || decimal.Round(request.Miktar, 2) != request.Miktar)
            return Reject("Tutar pozitif, 1.000.000 altında ve en fazla iki ondalıklı olmalıdır.");
        if (request.Aciklama?.Length > 100) return Reject("Açıklama en fazla 100 karakter olabilir.");
        if (operationId.HasValue && (!customerId.HasValue || operationId == Guid.Empty))
            return Reject("Geçersiz işlem kimliği.");

        var fingerprint = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(JsonSerializer.Serialize(request))));
        await using var transaction = await context.Database.BeginTransactionAsync(cancellationToken);
        try
        {
            if (operationId.HasValue)
            {
                // Serialize equal keys before a receipt exists; no automatic HTTP retry.
                await context.Database.ExecuteSqlInterpolatedAsync(
                    $"SELECT pg_advisory_xact_lock(hashtextextended({operationId.Value.ToString()}, 0))", cancellationToken);
                await using var lookup = context.Database.GetDbConnection().CreateCommand();
                lookup.Transaction = transaction.GetDbTransaction();
                lookup.CommandText = "SELECT actor_id, fingerprint, response_json FROM transfer_requests WHERE operation_id = @id";
                var id = lookup.CreateParameter(); id.ParameterName = "id"; id.Value = operationId.Value; lookup.Parameters.Add(id);
                TransferSonucDto? replay = null;
                await using (var reader = await lookup.ExecuteReaderAsync(cancellationToken))
                {
                    if (await reader.ReadAsync(cancellationToken))
                        replay = reader.GetInt32(0) != customerId ? Reject("İşlem anahtarı başka bir kullanıcıya ait.", 403)
                            : reader.GetString(1) != fingerprint ? Reject("Aynı işlem anahtarı farklı içerikle kullanılamaz.", 409)
                            : JsonSerializer.Deserialize<TransferSonucDto>(reader.GetString(2))!;
                }
                if (replay is not null)
                {
                    await transaction.CommitAsync(cancellationToken);
                    return replay;
                }
            }

            async Task<TransferSonucDto> Complete(TransferSonucDto result)
            {
                if (operationId.HasValue)
                {
                    var json = JsonSerializer.Serialize(result);
                    await context.Database.ExecuteSqlInterpolatedAsync(
                        $"INSERT INTO transfer_requests (operation_id, actor_id, fingerprint, response_json) VALUES ({operationId.Value}, {customerId!.Value}, {fingerprint}, CAST({json} AS jsonb))", cancellationToken);
                }
                await transaction.CommitAsync(cancellationToken);
                return result;
            }

            var accounts = await context.Hesaplars.FromSqlInterpolated(
                $"SELECT * FROM hesaplar WHERE hesap_id = {request.GonderenId} OR hesap_id = {request.AliciId} ORDER BY hesap_id FOR UPDATE")
                .ToListAsync(cancellationToken);
            var sender = accounts.SingleOrDefault(account => account.HesapId == request.GonderenId);
            var receiver = accounts.SingleOrDefault(account => account.HesapId == request.AliciId);
            if (sender is null || receiver is null) return await Complete(Reject("Hesap bulunamadı."));
            if (!isAdmin && sender.MusteriId != customerId) return await Complete(Reject("Gönderen hesap size ait değil.", 403));
            if (sender.AktifMi == false || receiver.AktifMi == false || sender.Bakiye is null || receiver.Bakiye is null)
                return await Complete(Reject("Hesap aktif değil veya bakiye bilgisi eksik."));
            if (sender.Bakiye < request.Miktar) return await Complete(Reject("Yetersiz bakiye."));

            sender.Bakiye -= request.Miktar;
            receiver.Bakiye += request.Miktar;
            context.IslemHareketleris.Add(new IslemHareketleri
            {
                GonderenHesapId = request.GonderenId, AliciHesapId = request.AliciId,
                Miktar = request.Miktar, IslemTarihi = DateTime.UtcNow,
                Aciklama = string.IsNullOrEmpty(request.Aciklama) ? "Para Transferi" : request.Aciklama
            });
            await context.SaveChangesAsync(cancellationToken);
            return await Complete(new TransferSonucDto
            {
                Basarili = true, Mesaj = "Transfer başarıyla gerçekleşti.", YeniBakiye = sender.Bakiye
            });
        }
        catch
        {
            activity?.SetStatus(System.Diagnostics.ActivityStatusCode.Error);
            await transaction.RollbackAsync(CancellationToken.None);
            throw;
        }
    }
}
