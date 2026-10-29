using BankBackend.Models;
using Microsoft.EntityFrameworkCore;

namespace BankBackend.Data;

// A distinct model/cache key: the baseline context still owns its original schema.
public sealed class AccountDbContext(DbContextOptions<BankDbContext> options) : BankDbContext(options)
{
    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        base.OnModelCreating(modelBuilder);
        modelBuilder.Entity<Hesaplar>().Ignore(account => account.Musteri);
        modelBuilder.Ignore<Musteriler>();
        modelBuilder.Ignore<RiskMasasi>();
        modelBuilder.Ignore<GenelIstatistik>();
    }
}
