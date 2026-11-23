namespace Bank.Infrastructure;

internal static class OperationRequestHeaders
{
    public static bool TryGetOptionalKey(IHeaderDictionary headers, out Guid? key)
    {
        key = null;
        if (!headers.TryGetValue("Idempotency-Key", out var header)) return true;
        if (header.Count != 1 || !Guid.TryParse(header[0], out var parsed) || parsed == Guid.Empty)
            return false;
        key = parsed;
        return true;
    }
}
