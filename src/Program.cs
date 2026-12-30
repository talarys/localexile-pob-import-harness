using System.Text.Json;
using System.Text.Json.Serialization;
using Waypoint.Pob;

// harness import --root <scratch-root> --xml <build.xml> --name <char> --out <result.json> [--account parity] [--league Standard] [--strict]
// harness batch  --root <scratch-root> --list <file: "xml-path<TAB>charname[<TAB>account]" per line> --out <result.json> [--account parity]
// harness check  --root <scratch-root>      (data availability only)
static class Program
{
    static readonly JsonSerializerOptions Json = new() { WriteIndented = true, DefaultIgnoreCondition = JsonIgnoreCondition.Never };

    static int Main(string[] args)
    {
        if (args.Length == 0) { Console.Error.WriteLine("usage: harness import|batch|check ..."); return 2; }
        string cmd = args[0];
        var o = new Dictionary<string, string>();
        for (int i = 1; i < args.Length; i++)
        {
            if (!args[i].StartsWith("--")) continue;
            string k = args[i][2..];
            o[k] = i + 1 < args.Length && !args[i + 1].StartsWith("--") ? args[++i] : "true";
        }
        string root = o.GetValueOrDefault("root") ?? "";
        if (cmd == "check")
        {
            bool ok = PobBuildImporter.IsDataAvailable(root, out var why);
            Console.WriteLine(ok ? "data available" : "NOT available: " + why);
            return ok ? 0 : 1;
        }
        string account = o.GetValueOrDefault("account") ?? "parity";
        string league = o.GetValueOrDefault("league") ?? "Standard";
        bool strict = o.ContainsKey("strict");
        var jobs = new List<(string Xml, string Name, string Account)>();
        if (cmd == "import")
            jobs.Add((o["xml"], o["name"], account));
        else if (cmd == "batch")
            foreach (string line in File.ReadAllLines(o["list"]))
            {
                if (string.IsNullOrWhiteSpace(line) || line.StartsWith('#')) continue;
                var p = line.Split('\t');
                jobs.Add((p[0], p[1], p.Length > 2 ? p[2] : account));
            }
        else { Console.Error.WriteLine("unknown command"); return 2; }

        var results = new List<object>();
        foreach (var (xml, name, acct) in jobs)
        {
            var sw = System.Diagnostics.Stopwatch.StartNew();
            string? exception = null;
            PobPreviewResult? prev = null;
            PobApplyResult? applied = null;
            try
            {
                string input = File.ReadAllText(xml);
                prev = PobBuildImporter.Preview(input, root, strict);
                if (prev.Success && prev.PreparedBuild is { } pb)
                    applied = PobSaveApplier.CreateAndApply(root, acct, name, league, pb);
            }
            catch (Exception ex) { exception = ex.GetType().Name + ": " + ex.Message; }
            results.Add(new
            {
                xml,
                name,
                account = acct,
                ms = sw.ElapsedMilliseconds,
                exception,
                previewSuccess = prev?.Success,
                warnings = prev?.Warnings ?? [],
                errors = prev?.Errors ?? [],
                preview = prev is null ? null : new
                {
                    prev.Class, prev.Ascendancy, prev.Bloodline, prev.Level, prev.Bandit, prev.PantheonMajor, prev.PantheonMinor,
                    prev.TreeVersion, prev.PassiveCount, prev.AscendancyNodeCount, prev.BloodlineNodeCount, prev.MasteryCount,
                    prev.ClusterCount, prev.TreeJewelCount, prev.TattooCount, prev.ExtraPassivePoints, prev.EquippedItemCount,
                    prev.SocketedGemCount, prev.ItemSummaries, prev.SkillSummaries, prev.Summary,
                },
                applied = applied is null ? null : new { applied.Ok, applied.Message, applied.IsRelational, applied.ImbuesLeftOut },
            });
            Console.Error.WriteLine($"{name}: preview={(prev?.Success)} applied={(applied?.Ok)} {exception}");
        }
        string outPath = o["out"];
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(outPath))!);
        File.WriteAllText(outPath, JsonSerializer.Serialize(cmd == "import" ? results[0] : results, Json));
        var chars = PobSaveApplier.ListAccountsAndCharacters(root);
        string charsPath = Path.ChangeExtension(outPath, ".characters.json");
        File.WriteAllText(charsPath, JsonSerializer.Serialize(chars, Json));
        return 0;
    }
}
