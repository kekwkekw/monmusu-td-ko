using System.Collections.Concurrent;
using System.Net;
using System.Text;
using System.Text.Json.Nodes;
using MonmusuMod.Core;

static class EditionTests
{
    static readonly Uri Branch = new("https://raw.githubusercontent.com/owner/repo/main/translations/ko/");
    static readonly string CommitA = new('a', 40);
    static readonly string CommitB = new('b', 40);

    static void Check(bool ok, string why)
    {
        if (!ok) throw new Exception(why);
    }

    public static void Run(Action<string, Action> test, string root)
    {
        string cache = Path.Combine(root, "edition-cache");
        string empty = Path.Combine(root, "no-bundle");
        using var network = new FakeGitHub(root);
        using var client = new HttpClient(network);
        PackageEdition Start(string bundle, string directory, Uri? address)
            => new(bundle, directory, client, address, _ => {}, _ => {});
        string? Staged(PackageEdition edition) => edition.Next.WaitAsync(TimeSpan.FromSeconds(5)).GetAwaiter().GetResult();
        byte[] Read(PackageEdition edition, FileEntry file) => edition.ReadAsync(file, CancellationToken.None).GetAwaiter().GetResult();

        test("Local boot and bundled reads do not wait for a GitHub reply", () =>
        {
            var gate = network.Pause = new(TaskCreationOptions.RunContinuationsAsynchronously);
            try
            {
                var edition = Task.Run(() => Start(root, Path.Combine(root, "local-boot"), Branch))
                    .WaitAsync(TimeSpan.FromSeconds(3)).GetAwaiter().GetResult();
                Check(!edition.Next.IsCompleted && edition.Package.RowCount == 0, "boot waited for network");
                Check(Read(edition, edition.Package.Manifest.Scenarios.Single()).Length > 0, "missing bundled payload");
                gate.SetResult(true);
                Check(Staged(edition) == edition.Package.Identity, "background update not published");
            }
            finally { gate.TrySetResult(true); network.Pause = null; }
        });

        test("Cold recovery pins manifest and common files without reading PNGs or novel payloads", () =>
        {
            network.Requests.Clear();
            var edition = Start(empty, cache, Branch);
            Check(Staged(edition) == edition.Package.Identity, "missing recovery");
            Check(network.Requests.Count == 4 && network.Requests.All(p => !p.EndsWith(".png") && !p.Contains("/novels/")),
                "unexpected cold requests: " + string.Join(", ", network.Requests));
        });
        test("Branch movement cannot redirect the running session's lazy novel or PNG", () =>
        {
            network.Revision = CommitB;
            var edition = Start(empty, cache, Branch);
            var before = edition.Package;
            string? next = Staged(edition);
            Check(next != null && next != before.Identity && before.TranslateName("人物") == "인물", "mixed versions");
            network.Requests.Clear();
            var novel = before.Manifest.Scenarios.Single();
            var image = before.Manifest.ImageFiles.Single();
            Check(before.WithNovel(novel, Read(edition, novel)).RowCount == 3, "wrong novel");
            var descriptor = before.Images!.Catalog.Entries.Single();
            Check(descriptor.Matches(before.Images.ReadAsync(descriptor, CancellationToken.None).GetAwaiter().GetResult()), "wrong PNG");
            Check(network.Requests.Count == 2 && network.Requests.All(p => p.Contains("/" + CommitA + "/")), "unbound source");
            Check(!File.Exists(Path.Combine(before.RootDirectory, image.Path)) &&
                Read(edition, image).Length > 0 && network.Requests.Count == 2, "duplicated or redownloaded PNG");
            var restart = Start(empty, cache, Branch);
            Check(restart.Package.Identity == next && restart.Package.TranslateName("人物") == "변경", "staged package not selected");
            Check(Staged(restart) == next, "wrong generation on restart");
        });
        test("Corrupt active common payload falls back to prior validated generation despite broken GitHub resolution", () =>
        {
            string selected = File.ReadAllText(Path.Combine(cache, "active.txt"));
            File.WriteAllText(Path.Combine(cache, "versions", selected, "names.json"), "damaged");
            network.Requests.Clear();
            network.Revision = "../main";
            var edition = Start(empty, cache, Branch);
            Check(Staged(edition) == null && network.Requests.Count == 1, "followed invalid commit");
            Check(edition.Package.TranslateName("人物") == "인물", "previous payload not selected");
            Check(File.ReadAllText(Path.Combine(cache, "active.txt")) == selected, "failed refresh published");
        });
        test("Local-only mode ignores cache, explicit GitHub pin needs no ref query", () =>
        {
            network.Requests.Clear();
            var offline = Start(root, cache, null);
            Check(Staged(offline) == null && offline.Package.RootDirectory == root && network.Requests.IsEmpty, "offline accessed CDN");
            var invalid = Start(root, cache, new Uri("https://raw.githubusercontent.com/owner/"));
            Check(!invalid.RemoteEnabled && invalid.Package.RootDirectory == root && network.Requests.IsEmpty, "invalid URL blocked local boot");
            var pin = new Uri(Branch.AbsoluteUri.Replace("/main/", "/" + CommitB + "/"));
            var explicitPin = Start(empty, Path.Combine(root, "fixed-commit"), pin);
            Check(Staged(explicitPin) != null && network.Requests.All(p => p.Contains("/" + CommitB + "/")), "used mutable origin");
        });
    }

    sealed class FakeGitHub : HttpMessageHandler
    {
        readonly string root;
        readonly byte[] nextNames = Encoding.UTF8.GetBytes("{\"人物\":\"변경\"}");
        public FakeGitHub(string root) => this.root = root;
        public readonly ConcurrentQueue<string> Requests = new();
        public TaskCompletionSource<bool>? Pause;
        public string Revision = CommitA;
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var uri = request.RequestUri!;
            Requests.Enqueue(uri.AbsoluteUri);
            if (uri.AbsoluteUri == "https://api.github.com/repos/owner/repo/commits/main")
            {
                if (Pause != null) await Pause.Task.WaitAsync(token);
                Check(request.Headers.UserAgent.Any(), "GitHub needs a user-agent");
                return new(HttpStatusCode.OK) { Content = new StringContent("{\"sha\":\"" + Revision + "\"}") };
            }
            var parts = uri.AbsolutePath.Trim('/').Split('/');
            string commit = parts[2];
            Check(uri.Host == Branch.Host && (commit == CommitA || commit == CommitB) &&
                uri.AbsolutePath.StartsWith("/owner/repo/" + commit + "/translations/ko/"), "unapproved URL " + uri);
            string path = string.Join("/", parts.Skip(5));
            byte[] bytes = File.ReadAllBytes(TranslationPackage.ResolvePath(root, path));
            if (commit == CommitB && path == "manifest.json")
            {
                var manifest = JsonNode.Parse(bytes)!;
                manifest["names"]!["sha256"] = TranslationPackage.Hash(nextNames);
                bytes = Encoding.UTF8.GetBytes(manifest.ToJsonString());
            }
            else if (commit == CommitB && path == "names.json") bytes = nextNames;
            return new(HttpStatusCode.OK) { Content = new ByteArrayContent(bytes) };
        }
    }
}
