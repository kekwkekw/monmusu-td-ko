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
            string selected = File.ReadAllText(Path.Combine(PackageCache.StateRoot(cache, Branch), "active.txt"));
            File.WriteAllText(Path.Combine(cache, "versions", selected, "names.json"), "damaged");
            network.Requests.Clear();
            network.Revision = "../main";
            var edition = Start(empty, cache, Branch);
            Check(Staged(edition) == null && network.Requests.Count == 1, "followed invalid commit");
            Check(edition.Package.TranslateName("人物") == "인물", "previous payload not selected");
            Check(File.ReadAllText(Path.Combine(PackageCache.StateRoot(cache, Branch), "active.txt")) == selected, "failed refresh published");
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
        test("Same bundled SHA retains CDN, changed SHA wins across failed refresh, then accepts validated refresh", () =>
        {
            string dir = Path.Combine(root, "reinstall");
            string file = Path.Combine(root, "manifest.json");
            byte[] original = File.ReadAllBytes(file);
            try
            {
                network.Revision = CommitB;
                var first = Start(root, dir, Branch);
                var staged = Staged(first);
                Check(staged != null && staged != first.Package.Identity, "fixture did not stage B");
                network.Revision = "../main";
                var unchanged = Start(root, dir, Branch);
                Check(unchanged.Package.Identity == staged && Staged(unchanged) == null, "same bundle lost cache");
                File.WriteAllBytes(file, original.Append((byte)32).ToArray());
                for (int i = 0; i < 2; i++)
                {
                    var changed = Start(root, dir, Branch);
                    Check(changed.Package.RootDirectory == root && changed.Package.Identity != first.Package.Identity &&
                        Staged(changed) == null, "stale cache outranked replacement bundle");
                }
                network.Revision = CommitB;
                var accepted = Start(root, dir, Branch);
                string? updated = Staged(accepted);
                var reboot = Start(root, dir, Branch);
                Check(updated != null && reboot.Package.Identity == updated && Staged(reboot) == updated, "refresh not acknowledged");
            }
            finally { File.WriteAllBytes(file, original); }
        });
        test("Two origins share verified objects but never select each other's active or previous", () =>
        {
            var dir = Path.Combine(root, "origin-test");
            var other = new Uri(Branch.AbsoluteUri.Replace("/main/", "/" + CommitA + "/"));
            network.Revision = CommitB;
            var b = Staged(Start(root, dir, Branch));
            var firstA = Start(root, dir, other);
            var a = Staged(firstA);
            Check(a == firstA.Package.Identity && a != b, "origin B leaked into A");
            network.Revision = CommitA;
            var switched = Start(root, dir, Branch);
            Check(switched.Package.Identity == b && Staged(switched) == a, "A overwrote B");
            string previous = Path.Combine(PackageCache.StateRoot(dir, Branch), "previous.txt");
            Check(File.ReadAllText(previous) == b && !File.Exists(Path.Combine(PackageCache.StateRoot(dir, other), "previous.txt")),
                "previous pointers shared");
            Check(PackageCache.StateRoot(dir, new Uri(Branch.AbsoluteUri.TrimEnd('/'))) == PackageCache.StateRoot(dir, Branch), "URL slash");
        });
        test("Damaged replacement bundle does not claim a new baseline or lose a valid cache", () =>
        {
            string dir = Path.Combine(root, "bad-bundle");
            network.Revision = CommitB;
            string? staged = Staged(Start(root, dir, Branch));
            string state = PackageCache.StateRoot(dir, Branch);
            string receipt = File.ReadAllText(Path.Combine(state, "bundled.txt"));
            string broken = Path.Combine(root, "incomplete");
            Directory.CreateDirectory(broken);
            File.WriteAllText(Path.Combine(broken, "manifest.json"), "{}");
            network.Revision = "../main";
            var live = Start(broken, dir, Branch);
            Check(live.Package.Identity == staged && Staged(live) == null &&
                File.ReadAllText(Path.Combine(state, "bundled.txt")) == receipt, "bad receipt");
        });
        test("Unknown remote schema requests one nonblocking update notice without advancing active", () =>
        {
            string dir = Path.Combine(root, "future-format");
            network.Revision = CommitB;
            string? old = Staged(Start(root, dir, Branch));
            network.Future = true;
            int notices = 0;
            try
            {
                var live = new PackageEdition(root, dir, client, Branch, _ => {}, _ => {}, () => notices++);
                Check(live.Package.Identity == old && Staged(live) == null && notices == 1, "update notice");
                Check(File.ReadAllText(Path.Combine(PackageCache.StateRoot(dir, Branch), "active.txt")) == old, "lost active");
            }
            finally { network.Future = false; }
        });
        foreach (var status in new[] { HttpStatusCode.Forbidden, HttpStatusCode.TooManyRequests })
        test($"HTTP {(int)status} persists per-origin cooldown without blocking local reads", () =>
        {
            string dir = Path.Combine(root, "limit-" + (int)status);
            network.Requests.Clear();
            network.Error = status;
            try
            {
                var local = Start(root, dir, Branch);
                Check(Staged(local) == null && Read(local, local.Package.Manifest.Scenarios.Single()).Length > 0, "local blocked");
            }
            finally { network.Error = null; }
            Check(Staged(Start(root, dir, Branch)) == null && network.Requests.Count == 1, "rate limit retried");
            Check(Staged(Start(root, dir, new Uri(Branch.AbsoluteUri.Replace("/main/", "/" + CommitA + "/")))) != null, "cross-origin cooldown");
            File.WriteAllText(Path.Combine(PackageCache.StateRoot(dir, Branch), "retry-api.txt"), "1");
            Check(Staged(Start(root, dir, Branch)) != null, "expired backoff persisted");
        });
        test("API cooldown still permits uncached pinned files on the same branch", () =>
        {
            string dir = Path.Combine(root, "api-only");
            network.Revision = CommitA;
            var initial = Start(empty, dir, Branch);
            Check(Staged(initial) != null, "pin missing");
            network.Error = HttpStatusCode.Forbidden;
            try { Check(Staged(Start(empty, dir, Branch)) == null, "403 ignored"); }
            finally { network.Error = null; }
            network.Requests.Clear();
            var session = Start(empty, dir, Branch);
            Check(Staged(session) == null && network.Requests.IsEmpty, "unnecessary API request");
            Check(Read(session, session.Package.Manifest.Scenarios.Single()).Length > 0 &&
                Read(session, session.Package.Manifest.ImageFiles.Single()).Length > 0 &&
                network.Requests.Count == 2, "API blocked raw data");
        });
        test("Identical bundle skips object and generation writes and cannot revive old pointers", () =>
        {
            var dir = Path.Combine(root, "exact-bundle");
            network.Revision = CommitA;
            var same = Start(root, dir, Branch);
            string state = PackageCache.StateRoot(dir, Branch);
            Check(Staged(same) == same.Package.Identity && !Directory.Exists(Path.Combine(dir, "versions")) &&
                !Directory.Exists(Path.Combine(dir, "objects")) && File.Exists(Path.Combine(state, same.Package.Identity + ".txt")), "duplicated bundle");
            network.Revision = CommitB;
            string old = Staged(Start(root, dir, Branch))!;
            File.WriteAllText(Path.Combine(dir, "active.txt"), old);
            File.WriteAllText(Path.Combine(state, "previous.txt"), old);
            File.Delete(Path.Combine(state, "bundled.txt"));
            network.Revision = CommitA;
            Check(Staged(Start(root, dir, Branch)) == same.Package.Identity, "failed to acknowledge reinstall");
            Check(!File.Exists(Path.Combine(state, "active.txt")) && !File.Exists(Path.Combine(state, "previous.txt")), "stale selection");
            var reboot = Start(root, dir, Branch);
            Check(reboot.Package.RootDirectory == root && Staged(reboot) == same.Package.Identity, "legacy reactivated");
        });
        test("Cache trim keeps live, previous and other origins, recent objects and user backups", () =>
        {
            string dir = Path.Combine(root, "maintenance");
            string backup = Path.Combine(root, "MonmusuMod-backups", "old", "previous.cfg");
            DateTime old = DateTime.UtcNow.AddDays(-60);
            void OldFile(string path, byte[] bytes)
            {
                Directory.CreateDirectory(Path.GetDirectoryName(path)!);
                File.WriteAllBytes(path, bytes);
                File.SetLastWriteTimeUtc(path, old);
            }
            string Seed(int i, string? state, string? pointer)
            {
                var manifest = JsonNode.Parse(File.ReadAllBytes(Path.Combine(root, "manifest.json")))!;
                byte[] blob = new byte[] { (byte)i };
                string hash = TranslationPackage.Hash(blob);
                manifest["scenarios"]![0]!["sha256"] = hash;
                byte[] body = Encoding.UTF8.GetBytes(manifest.ToJsonString());
                string id = TranslationPackage.Hash(body);
                OldFile(Path.Combine(dir, "versions", id, "manifest.json"), body);
                OldFile(Path.Combine(dir, "objects", hash), blob);
                if (state != null) OldFile(Path.Combine(state, pointer!), Encoding.ASCII.GetBytes(id));
                return id;
            }
            string branch = PackageCache.StateRoot(dir, Branch);
            string other = PackageCache.StateRoot(dir, new Uri("https://other.invalid/"));
            var keep = new[] { Seed(1, branch, "active.txt"), Seed(2, branch, "previous.txt"), Seed(3, other, "active.txt") };
            string expired = Seed(4, null, null);
            OldFile(Path.Combine(branch, expired + ".txt"), Encoding.ASCII.GetBytes(CommitA));
            OldFile(backup, new byte[] { 42 });
            string recent = Path.Combine(dir, "objects", new string('f',64));
            File.WriteAllText(recent, "recent");
            var live = TranslationPackage.Load(root, false);
            var livePath = Path.Combine(dir, "objects", live.Manifest.Scenarios.Single().Sha256);
            OldFile(livePath, File.ReadAllBytes(Path.Combine(root, "novels/test.json")));
            var damaged = Path.Combine(dir, "versions", new string('d', 64), "manifest.json");
            OldFile(damaged, new byte[] { 0 });
            string stamp = Path.Combine(dir, "maintenance.txt");
            File.WriteAllText(stamp, "");
            File.SetLastWriteTimeUtc(stamp, DateTime.UtcNow.AddDays(30));
            OldFile(Path.Combine(dir, "versions", expired, live.Manifest.Scenarios.Single().Path), new byte[] { 0 });
            CacheMaintenance.Trim(dir, live, _ => {});
            Check(File.Exists(damaged) && File.GetLastWriteTimeUtc(stamp) <= DateTime.UtcNow.AddMinutes(5),
                "damaged inactive cache or future stamp blocked cleanup");
            Check(keep.All(id => Directory.Exists(Path.Combine(dir,"versions",id))) &&
                File.Exists(livePath) && File.Exists(recent) && File.ReadAllBytes(backup).Single() == 42, "removed retained files");
            Check(!Directory.Exists(Path.Combine(dir,"versions",expired)) && !File.Exists(Path.Combine(branch,expired+".txt")) &&
                Directory.GetFiles(Path.Combine(dir,"objects")).Length == 5, "incorrect cache collection");
        });
        test("Retired origin cannot resurrect an unscoped pointer, shared generation remains usable", () =>
        {
            string dir = Path.Combine(root, "shared-retirement");
            network.Revision = CommitB;
            var remote = Start(empty, dir, Branch);
            string id = Staged(remote)!;
            string state = PackageCache.StateRoot(dir, Branch);
            var other = new Uri("https://active.invalid/");
            var activeState = PackageCache.StateRoot(dir, other);
            Directory.CreateDirectory(activeState);
            File.WriteAllText(Path.Combine(activeState, "active.txt"), id);
            File.WriteAllText(Path.Combine(dir, "active.txt"), id);
            var live = TranslationPackage.Load(root, false);
            void Trim() => CacheMaintenance.Trim(dir, live, _ => {}, other);
            Trim();
            var aged = DateTime.UtcNow.AddDays(-100);
            File.SetLastWriteTimeUtc(Path.Combine(state, "active.txt"), aged);
            File.SetLastWriteTimeUtc(Path.Combine(state, "inactive-since.txt"), aged);
            File.SetLastWriteTimeUtc(Path.Combine(dir, "maintenance.txt"), aged);
            foreach (string path in Directory.GetFiles(Path.Combine(dir, "versions", id)))
                File.SetLastWriteTimeUtc(path, aged);
            Trim();
            Check(File.Exists(Path.Combine(state, "retired-active.txt")) && File.Exists(Path.Combine(dir, "active.txt"))
                && File.Exists(Path.Combine(state, id + ".txt")), "shared pins or legacy grace lost");
            Check(PackageCache.LoadPreferred(empty, dir, other, _ => {}, false).Identity == id, "shared generation lost");
            bool rejected = false;
            try { PackageCache.LoadPreferred(empty, dir, Branch, _ => {}, false); }
            catch (Exception ex) when (ex is IOException or InvalidDataException) { rejected = true; }
            Check(rejected, "retired origin consumed legacy pointer");
        });
        test("Retired and legacy pointers age across successful refreshes, offline selection resets grace", () =>
        {
            string dir = Path.Combine(root, "retirement");
            var live = TranslationPackage.Load(root, false);
            var alternate = new Uri("https://other.invalid/");
            var active = PackageCache.StateRoot(dir, Branch);
            var idle = PackageCache.StateRoot(dir, alternate);
            string blob = Path.Combine(dir, "objects", new string('b',64));
            string index = Path.Combine(dir, "versions", new string('d',64), "manifest.json");
            void Put(string path, string value, int days = 180)
            {
                Directory.CreateDirectory(Path.GetDirectoryName(path)!);
                File.WriteAllText(path, value);
                File.SetLastWriteTimeUtc(path, DateTime.UtcNow.AddDays(-days));
            }
            var messages = new List<string>();
            void Collect()
            {
                Put(Path.Combine(dir, "maintenance.txt"), "");
                CacheMaintenance.Trim(dir, live, messages.Add, Branch);
            }
            Put(blob, "unused");
            Put(index, "broken");
            Put(Path.Combine(dir, "previous.txt"), "bad id");
            Put(Path.Combine(active, "active.txt"), live.Identity);
            Put(Path.Combine(idle, "active.txt"), new string('c',64));
            Put(Path.Combine(idle, "previous.txt"), new string('d',64));
            Collect();
            string marker = Path.Combine(idle, "inactive-since.txt");
            Check(File.Exists(marker) && File.Exists(blob) && messages.Any(m => m.Contains("KEEP_OBJECTS")), "first observation lost offline state");
            Put(marker, "", 91);
            PackageCache.LoadPreferred(root, dir, alternate, _ => {}, false);
            Check(!File.Exists(marker), "offline selection did not reset inactivity");
            Collect();
            Put(marker, "", 89);
            Put(Path.Combine(dir, "inactive-since.txt"), "", 91);
            Collect();
            Check(File.Exists(Path.Combine(dir, "retired-previous.txt")) && File.Exists(blob), "legacy isolation or grace");
            Put(marker, "", 91);
            Collect();
            Check(!File.Exists(blob) && File.Exists(index) && File.Exists(Path.Combine(active, "active.txt")) &&
                File.Exists(Path.Combine(idle, "retired-active.txt")) && File.Exists(Path.Combine(idle, "retired-previous.txt")),
                "retired origins still block collection or current data lost");
            Put(blob, "unused");
            Put(Path.Combine(active, "previous.txt"), new string('c',64));
            Collect();
            Check(File.Exists(blob), "active missing generation must protect objects");
            Put(Path.Combine(active, "previous.txt"), live.Identity);
            Put(Path.Combine(idle, "active.txt"), "malformed");
            Collect();
            Check(!File.Exists(blob) && messages.Any(m => m.Contains("INVALID_POINTER")), "malformed pointer stalled unrelated cleanup");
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
        public bool Future;
        public HttpStatusCode? Error;
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var uri = request.RequestUri!;
            Requests.Enqueue(uri.AbsoluteUri);
            if (Error.HasValue) return new(Error.Value);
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
            if (Future && path == "manifest.json")
                return new(HttpStatusCode.OK) { Content = new StringContent("{\"schema\":\"future-v3\"}") };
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
