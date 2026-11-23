using System.Text.Json;
using Bank.Infrastructure;
using BankBackend.Data;
using BankBackend.DTOs;
using BankBackend.Interfaces;
using BankBackend.Models;
using Microsoft.EntityFrameworkCore;

namespace BankBackend.Services;

public class TransferService(BankDbContext context) : ITransferService
{
    public Task<TransferSonucDto> ParaTransferiYapAsync(TransferDto request) =>
        ExecuteAsync(request, null, null, true, CancellationToken.None);

    public async Task<TransferSonucDto> ExecuteAsync(TransferDto request, Guid? operationId,
        int? customerId, bool isAdmin, CancellationToken cancellationToken = default, bool receiptOnly = false)
    {
        using var activity = ServiceTelemetry.Activities.StartActivity("accounts.atomic-transfer");
        static TransferSonucDto Reject(string message, int code = 400) =>
            new() { Basarili = false, Mesaj = message, StatusCode = code };
        if (request.GonderenId <= 0 || request.AliciId <= 0 || request.GonderenId == request.AliciId)
            return Reject("Farklı ve geçerli iki hesap seçin.");
        if (request.Miktar <= 0 || request.Miktar >= 1000000 || decimal.Round(request.Miktar, 2) != request.Miktar)
            return Reject("Tutar pozitif, 1.000.000 altında ve en fazla iki ondalıklı olmalıdır.");
        if (request.Aciklama?.Length > 100) return Reject("Açıklama en fazla 100 karakter olabilir.");
        if ((operationId.HasValue && (!customerId.HasValue || operationId == Guid.Empty)) || (receiptOnly && !operationId.HasValue))
            return Reject("Geçersiz işlem kimliği.");

        var fingerprint = OperationReceipts.Fingerprint(JsonSerializer.Serialize(request));
        await using var transaction = await context.Database.BeginTransactionAsync(cancellationToken);
        try
        {
            if (operationId.HasValue)
            {
                var receipt = await OperationReceipts.LockAndFindAsync(context, transaction, operationId.Value, cancellationToken);
                if (receipt is not null)
                {
                    var replay = receipt.ActorId != customerId ? Reject("İşlem anahtarı başka bir kullanıcıya ait.", 403)
                        : receipt.Fingerprint != fingerprint ? Reject("Aynı işlem anahtarı farklı içerikle kullanılamaz.", 409)
                        : JsonSerializer.Deserialize<TransferSonucDto>(receipt.ResponseJson)!;
                    await transaction.CommitAsync(cancellationToken);
                    return replay;
                }
            }
            if (receiptOnly)
                return Reject("Bu işlem anahtarı için kayıtlı transfer makbuzu bulunamadı.", 412);

            async Task<TransferSonucDto> Complete(TransferSonucDto result)
            {
                if (operationId.HasValue)
                    await OperationReceipts.WriteAsync(context, operationId.Value, customerId!.Value, fingerprint, result, cancellationToken);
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
