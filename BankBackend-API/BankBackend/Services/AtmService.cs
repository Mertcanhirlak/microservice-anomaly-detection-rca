using System.Text.Json;
using BankBackend.Data;
using BankBackend.Models;
using Microsoft.EntityFrameworkCore;

namespace BankBackend.Services;

public sealed record AtmResult(int StatusCode, decimal? Balance = null);

public sealed class AtmService(BankDbContext database)
{
    private const decimal MaximumBalance = 9_999_999_999_999.99m; // numeric(15,2)

    public async Task<AtmResult> ExecuteAsync(int accountId, decimal amount, bool withdrawal, Guid? operationId,
        int actorId, CancellationToken cancellationToken = default)
    {
        if (accountId <= 0 || amount <= 0 || amount > MaximumBalance || decimal.Round(amount, 2) != amount
            || (operationId.HasValue && (actorId <= 0 || operationId == Guid.Empty)))
            return new AtmResult(400);

        await using var transaction = await database.Database.BeginTransactionAsync(cancellationToken);
        var fingerprint = string.Empty;
        if (operationId is Guid key)
        {
            fingerprint = OperationReceipts.Fingerprint(FormattableString.Invariant($"ATM:{accountId}:{withdrawal}:{amount:F2}"));
            var receipt = await OperationReceipts.LockAndFindAsync(database, transaction, key, cancellationToken);
            if (receipt is not null)
            {
                if (receipt.ActorId != actorId) return new AtmResult(403);
                if (receipt.Fingerprint != fingerprint) return new AtmResult(409);
                return JsonSerializer.Deserialize<AtmResult>(receipt.ResponseJson)!;
            }
        }

        var account = (await database.Hesaplars.FromSqlInterpolated(
            $"SELECT * FROM hesaplar WHERE hesap_id = {accountId} FOR UPDATE").ToListAsync(cancellationToken)).SingleOrDefault();
        var result = new AtmResult(400);
        if (account is not null && account.AktifMi != false &&
            (database is not AccountDbContext || (account.AktifMi == true && account.Bakiye.HasValue)))
        {
            var balance = account.Bakiye.GetValueOrDefault() + (withdrawal ? -amount : amount);
            if (balance >= 0 && balance <= MaximumBalance)
            {
                account.Bakiye = balance;
                database.IslemHareketleris.Add(new IslemHareketleri
                {
                    GonderenHesapId = withdrawal ? accountId : null,
                    AliciHesapId = withdrawal ? null : accountId,
                    Miktar = amount,
                    IslemTarihi = DateTime.UtcNow,
                    Aciklama = withdrawal ? "ATM Para Çekme" : "ATM Para Yatırma"
                });
                await database.SaveChangesAsync(cancellationToken);
                result = new AtmResult(200, balance);
            }
        }

        if (operationId.HasValue)
            await OperationReceipts.WriteAsync(database, operationId.Value, actorId, fingerprint, result, cancellationToken);
        await transaction.CommitAsync(cancellationToken);
        return result;
    }
}
