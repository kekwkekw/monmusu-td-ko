using System.Net;
using System.Text;

namespace MonmusuMod.Core;

public sealed class UnsupportedSchemaException : NotSupportedException
{
    public UnsupportedSchemaException(string kind, string schema) : base($"Unsupported {kind} schema: {schema}") { }
}

// Cool down requests to this origin only. Local reads never go through here.
internal static class CdnRequest
{
    public static async Task<HttpResponseMessage> SendAsync(HttpClient client, HttpRequestMessage request,
        string state, CancellationToken token)
    {
        var uri = request.RequestUri!;
        bool api = uri.Host == "api.github.com";
        string path = Path.Combine(state, api ? "retry-api.txt" : "retry-files.txt");
        string target = uri.Host + "/" + Path.GetFileName(uri.AbsolutePath);
        long now = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        long until = 0;
        try { if (File.Exists(path)) long.TryParse(File.ReadAllText(path), out until); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
        if (until > now && until <= now + 3600)
            throw new HttpRequestException($"MM_CDN_COOLDOWN remaining_seconds={until - now} target={target}");

        HttpResponseMessage response;
        try { response = await client.SendAsync(request, token).WaitAsync(token).ConfigureAwait(false); }
        catch (OperationCanceledException ex)
        {
            throw new OperationCanceledException($"CDN 요청 시간 초과 또는 취소 {target}", ex, token);
        }
        catch (HttpRequestException ex)
        {
            var cause = ex.GetBaseException();
            string hint = cause is System.Security.Authentication.AuthenticationException ||
                ex.InnerException is System.Security.Authentication.AuthenticationException
                ? " TLS 인증서, PC 시각 및 프록시 확인." : " 네트워크 연결 확인.";
            throw new HttpRequestException($"CDN {target}{hint} {cause.Message}", ex, ex.StatusCode);
        }
        if (response.IsSuccessStatusCode) return response;
        using (response)
        {
            if (response.StatusCode is HttpStatusCode.Forbidden or HttpStatusCode.TooManyRequests)
            {
                var retry = response.Headers.RetryAfter;
                now = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
                long seconds = retry?.Delta is TimeSpan delta ? (long)delta.TotalSeconds :
                    retry?.Date is DateTimeOffset date ? date.ToUnixTimeSeconds() - now :
                    response.Headers.TryGetValues("X-RateLimit-Reset", out var values) &&
                    long.TryParse(values.FirstOrDefault(), out long reset) ? reset - now : 300;
                seconds = Math.Clamp(seconds, 1, 3600);
                var bytes = Encoding.ASCII.GetBytes((now + seconds).ToString());
                try { await PackageCache.AtomicWrite(path, bytes, token).ConfigureAwait(false); }
                catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
                bool limited = response.StatusCode == HttpStatusCode.TooManyRequests ||
                    response.Headers.TryGetValues("X-RateLimit-Remaining", out var remaining) && remaining.Contains("0");
                string hint = limited ? "요청 한도 도달" : "접근 거부. 주소와 권한 확인";
                throw new HttpRequestException($"CDN HTTP {(int)response.StatusCode} {target} {hint}, {seconds}초 후 재시도 가능", null, response.StatusCode);
            }
            throw new HttpRequestException($"CDN HTTP {(int)response.StatusCode} {target}", null, response.StatusCode);
        }
    }

    public static async Task<byte[]> ReadAsync(HttpClient client, Uri uri, string state, CancellationToken token)
    {
        using var request = new HttpRequestMessage(HttpMethod.Get, uri);
        using var response = await SendAsync(client, request, state, token).ConfigureAwait(false);
        return await response.Content.ReadAsByteArrayAsync(token).ConfigureAwait(false);
    }
}
