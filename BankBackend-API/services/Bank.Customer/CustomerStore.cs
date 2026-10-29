using System.Security.Cryptography;
using System.Text;
using Bank.Infrastructure;
using Npgsql;

namespace Bank.Customer;

public sealed record CustomerProfile(int MusteriId, string Ad, string Soyad, string TcKimlikNo, string Rol, DateTime KayitTarihi, bool AktifMi);
public sealed record CustomerInput(int MusteriId, string Ad, string Soyad, string TcKimlikNo, string? Sifre, string? Rol);
public sealed record LoginInput(string? TcKimlikNo, string? Sifre);
public sealed record StoredCustomer(CustomerProfile Profile, string Password)
{
    public CustomerSummary Summary => new(Profile.MusteriId, Profile.Ad, Profile.Soyad, Profile.Rol, Profile.AktifMi);
}

public sealed class CustomerStore(NpgsqlDataSource database)
{
    public static string Hash(string value) => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(value))).ToLowerInvariant();

    public async Task<List<StoredCustomer>> QueryAsync(string condition = "true", CancellationToken cancellationToken = default,
        params (string Name, object Value)[] parameters)
    {
        await using var command = database.CreateCommand("SELECT musteri_id,ad,soyad,tc_kimlik_no,rol,kayit_tarihi,aktif_mi,sifre FROM musteriler WHERE " + condition + " ORDER BY musteri_id");
        foreach (var parameter in parameters) command.Parameters.AddWithValue(parameter.Name, parameter.Value);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        var result = new List<StoredCustomer>();
        while (await reader.ReadAsync(cancellationToken))
            result.Add(new StoredCustomer(new CustomerProfile(reader.GetInt32(0), reader.GetString(1), reader.GetString(2),
                reader.GetString(3).Trim(), reader.GetString(4), reader.GetDateTime(5), reader.GetBoolean(6)), reader.GetString(7)));
        return result;
    }

    public async Task<StoredCustomer?> FindAsync(int id, CancellationToken cancellationToken = default) =>
        (await QueryAsync("musteri_id=@id", cancellationToken, ("id", id))).SingleOrDefault();

    public async Task<int> CreateAsync(CustomerInput input, CancellationToken cancellationToken)
    {
        await using var command = database.CreateCommand("INSERT INTO musteriler(ad,soyad,tc_kimlik_no,sifre,rol) VALUES(@ad,@soyad,@tc,@sifre,@rol) RETURNING musteri_id");
        SetInput(command, input);
        return (int)(await command.ExecuteScalarAsync(cancellationToken))!;
    }

    public async Task<bool> UpdateAsync(int id, CustomerInput input, CancellationToken cancellationToken)
    {
        await using var command = database.CreateCommand("UPDATE musteriler SET ad=@ad,soyad=@soyad,tc_kimlik_no=@tc,sifre=CASE WHEN @sifre='' THEN sifre ELSE @sifre END,rol=@rol WHERE musteri_id=@id AND aktif_mi");
        SetInput(command, input);
        command.Parameters.AddWithValue("id", id);
        return await command.ExecuteNonQueryAsync(cancellationToken) == 1;
    }

    private static void SetInput(NpgsqlCommand command, CustomerInput input)
    {
        command.Parameters.AddWithValue("ad", input.Ad.Trim());
        command.Parameters.AddWithValue("soyad", input.Soyad.Trim());
        command.Parameters.AddWithValue("tc", input.TcKimlikNo);
        command.Parameters.AddWithValue("sifre", string.IsNullOrEmpty(input.Sifre) ? "" : Hash(input.Sifre));
        command.Parameters.AddWithValue("rol", (input.Rol ?? "MUSTERI").ToUpperInvariant());
    }

    public async Task<bool> RoleAsync(int id, string role, CancellationToken cancellationToken)
    {
        await using var command = database.CreateCommand("UPDATE musteriler SET rol=@rol WHERE musteri_id=@id AND aktif_mi");
        command.Parameters.AddWithValue("id", id); command.Parameters.AddWithValue("rol", role);
        return await command.ExecuteNonQueryAsync(cancellationToken) == 1;
    }

    public async Task<bool> DeactivateAsync(int id, CancellationToken cancellationToken)
    {
        await using var command = database.CreateCommand("UPDATE musteriler SET aktif_mi=false WHERE musteri_id=@id AND aktif_mi");
        command.Parameters.AddWithValue("id", id);
        return await command.ExecuteNonQueryAsync(cancellationToken) == 1;
    }

    public async Task<int> CountAsync(CancellationToken cancellationToken)
    {
        await using var command = database.CreateCommand("SELECT COUNT(*)::integer FROM musteriler WHERE aktif_mi");
        return (int)(await command.ExecuteScalarAsync(cancellationToken))!;
    }
}
