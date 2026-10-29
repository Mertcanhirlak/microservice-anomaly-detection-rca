using BankBackend.Interfaces;
using StackExchange.Redis;
using System;
using System.Text.Json;
using System.Threading.Tasks;

namespace BankBackend.Services
{
    public class CacheService : ICacheService
    {
        private readonly IDatabase _cacheDb;
        private readonly ILogger<CacheService> _logger;

        public CacheService(IConnectionMultiplexer connection, ILogger<CacheService> logger)
        {
            _cacheDb = connection.GetDatabase();
            _logger = logger;
        }

        public async Task<T?> GetAsync<T>(string key)
        {
            try
            {
                var value = await _cacheDb.StringGetAsync(key);
                if (value.HasValue)
                {
                    return JsonSerializer.Deserialize<T>(value!);
                }
            }
            catch (Exception exception)
            {
                _logger.LogWarning(exception, "Redis cache read failed for {CacheKey}", key);
            }
            
            return default;
        }

        public async Task SetAsync<T>(string key, T value, TimeSpan? expirationTime = null)
        {
            try
            {
                var options = new JsonSerializerOptions { ReferenceHandler = System.Text.Json.Serialization.ReferenceHandler.IgnoreCycles };
                var serializedValue = JsonSerializer.Serialize(value, options);

                if (expirationTime.HasValue)
                {
                    await _cacheDb.StringSetAsync(key, serializedValue, expirationTime.Value);
                }
                else
                {
                    await _cacheDb.StringSetAsync(key, serializedValue);
                }
            }
            catch (Exception exception)
            {
                _logger.LogWarning(exception, "Redis cache write failed for {CacheKey}", key);
            }
        }

        public async Task RemoveAsync(string key)
        {
            try
            {
                await _cacheDb.KeyDeleteAsync(key);
            }
            catch (Exception exception)
            {
                _logger.LogWarning(exception, "Redis cache delete failed for {CacheKey}", key);
            }
        }
    }
}
