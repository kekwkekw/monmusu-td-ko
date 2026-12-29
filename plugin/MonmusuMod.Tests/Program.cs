using System.Net;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using MonmusuMod.Core;

int passed = 0;
void Check(bool ok, string message) { if (!ok) throw new Exception(message); }
void Throws(Action act) { try { act(); } catch (InvalidDataException) { return; } throw new Exception("Expected rejection"); }
void Test(string name, Action action) { action(); passed++; Console.WriteLine("PASS " + name); }
string testRoot = Environment.GetEnvironmentVariable("MONMUSU_TEST_TEMP_ROOT") ?? Path.GetTempPath();
string root = Path.Combine(testRoot, "monmusu-mod-tests-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(root);
var jsonOptions = new JsonSerializerOptions { WriteIndented = true };
string policy = new('a', 64);
NovelRow Row(int position, string ko, bool hold = false) => new()
{
    RowId = "row:" + position, GridIndex = 0, HeaderRow = 0, RowIndex = position, SerializedRowIndex = position,
    SourceCells = new[] { "", "人物", "<b>同じ</b>\n$NAME", "voice" }, Jp = "<b>同じ</b>\n$NAME",
    JpSha256 = TranslationPackage.Hash(Encoding.UTF8.GetBytes("<b>同じ</b>\n$NAME")), Ko = hold ? null : ko,
    Hold = hold, Reason = hold ? "Reviewed hold" : "", ReviewStatus = "reviewed", ReviewId = "test-review",
    TranslationStatus = hold ? "hold" : "translated", PolicySha256 = policy
};
var document = new ReviewedNovel
{
    Schema = "monmusu-reviewed-novel-v1", ScenarioName = "exact-scene ", TotalRows = 4, ReviewedRows = 3, PendingRows = 1,
    Headers = new() { new() { GridIndex = 0, GridName = "exact-grid ", HeaderRow = 0, Columns = new[] { "Command", "Arg1", "Text", "Voice" }, TextColumn = 2 } },
    Rows = new() { Row(1, "<b>첫째</b>\n$NAME"), Row(2, "<b>둘째</b>\n$NAME"), Row(3, "", true) }
};
void WritePackage(string folder)
{
    Directory.CreateDirectory(Path.Combine(folder, "novels"));
    byte[] names = JsonSerializer.SerializeToUtf8Bytes(new Dictionary<string, string> { ["人物"] = "인물" });
    byte[] novel = JsonSerializer.SerializeToUtf8Bytes(document, jsonOptions);
    File.WriteAllBytes(Path.Combine(folder, "names.json"), names);
    File.WriteAllBytes(Path.Combine(folder, "novels/test.json"), novel);
    var manifest = new RuntimeManifest { Schema = "monmusu-runtime-manifest-v1", PolicySha256 = policy,
        Names = new() { Path = "names.json", Sha256 = TranslationPackage.Hash(names) },
        Scenarios = new() { new() { Path = "novels/test.json", Sha256 = TranslationPackage.Hash(novel), ScenarioName = document.ScenarioName } } };
    File.WriteAllBytes(Path.Combine(folder, "manifest.json"), JsonSerializer.SerializeToUtf8Bytes(manifest, jsonOptions));
}
try
{
    MasterDisplayTests.Run(Test);
    HelpBodyTests.Run(Test);
    Test("Novel speaker display and Korean readings keep approved overrides and unrelated markup", () =>
    {
        Check(NovelDisplay.Speaker("謎の声", null) == "의문의 목소리", "supplement");
        Check(NovelDisplay.Speaker("謎の声", "기존") == "기존", "approved first");
        Check(NovelDisplay.Speaker("謎の声!", null) == null, "exact only");
        Check(NovelDisplay.Speaker("リン（左右）", null) == "린(양쪽)" &&
            NovelDisplay.Speaker("スライム娘（正面）", null) == "슬라임 소녀(정면)", "page and log Param overrides");
        string text = "<b><ruby=ライバル>호적수</ruby></b><interval=0.8>";
        string ko = "<b><ruby=라이벌>호적수</ruby></b><interval=0.8>";
        Check(NovelDisplay.Korean(text) == ko && NovelDisplay.Korean(ko) == ko, "reading");
        Check(NovelDisplay.Korean("<ruby=ライバル>敵</ruby>") == "<ruby=ライバル>敵</ruby>", "unknown");
    });
    Test("Decorative captions remove JP positioning only from short Korean labels", () =>
    {
        const string replay = "<indent=-7%><cspace=-4.5>리<cspace=-3.5>플<cspace=-4>레<voffset=0.03em>이";
        Check(DecorativeCaption.Parse(replay)?.Text == "리플레이", "per-glyph baseline");
        Check(DecorativeCaption.Parse("<cspace=-2>육<cspace=2>성&<cspace=-2>상세")?.Text == "육성&상세" &&
            DecorativeCaption.Parse("E<indent=20>X<cspace=-6> 스<cspace=-3>킬")?.Text == "EX 스킬", "mixed native glyphs");
        Check(DecorativeCaption.Parse("육성&") == null && DecorativeCaption.Parse("EX 10 스킬") == null, "mixed counters");
        var colored = DecorativeCaption.Parse("<pos=-2%><color=#fa0>공<voffset=.03em>유</color> 중지");
        Check(colored?.Text == "<color=#fa0>공유</color> 중지" && colored.Plain == "공유 중지", "paint and space");
        var popup = DecorativeCaption.Parse("<scale=0.9><cspace=-4>성<cspace=-3>인<cspace=-6> <cspace=-4>장<cspace=-6>면<scale=0.7><cspace=-1><scale=0.9>");
        Check(popup?.Text == "성인 장면" && DecorativeCaption.Parse(popup.Text) == popup, "trailing tags");
        foreach (string value in new[] { "<cspace=2>キャンセル", "두\n줄", "<cspace=0\r\n>구매",
            "{0}장", "<sprite=3>구매", "최대 10명", "짧은<br>문구", "<size=20>이름", "설명문이어서 한 줄을 넘는 긴 글" })
            Check(DecorativeCaption.Parse(value) == null, value);
    });
    Test("Maple spacing follows the closest pair, preserves padding and handles narrow slots", () =>
    {
        DecorativeCaption.Glyph Sample(char c) => c is '닫' or '기' ? new(.88f, .005f, .005f) : new(.88f, .04f, .04f);
        DecorativeCaption.Metrics Measure(string s) => DecorativeCaption.Parse(s)!.Measure(Sample);
        var close = Measure("닫기");
        Check(close.Fit(66.7f, 18, -12.98f, false) == (20, 18), "small negative tracking");
        Check(Measure("취소").Fit(189, 28, 0, true) == (16, 28), "two letters");
        Check(Measure("모두 닫기").Fit(173, 23, 0, false).Tracking > Measure("리플레이").Fit(115, 24, 0, false).Tracking, "tight internal pair");
        var narrow = Measure("팔로우 완료");
        var (spacing, point) = narrow.Fit(111, 24, 0, false);
        Check(point < 24 && (narrow.Advance + spacing * .01f * 5) * point < 111, "narrow fixed label");
        Check(narrow.Fit(111, 24, 0, true).Size == 24 && close.Fit(26, 30, 0, false) == (0, 30), "native sizing and stacked labels");
    });
    Test("Korean TMP weight presets preserve plain labels and custom values", () =>
    {
        var balanced = MonmusuMod.UiWeightSettings.Default;
        Check(balanced.Resolve(.26f, .26f, false) == (.36f, .36f), "normal");
        Check(balanced.Resolve(.20f, .20f, true) == (.31f, .31f), "decorative");
        var emphasis = balanced with { Mode = 2 };
        Check(emphasis.Resolve(.20f, .20f, true) == (.35f, .33f), "decorative emphasis");
        Check(emphasis.Resolve(.03f, 0, true) == (.10f, 0), "plain decorative emphasis");
        Check(balanced.TuneShadow(true, .2f) && emphasis.TuneShadow(true, .2f) &&
              !balanced.TuneShadow(false, .26f) && !balanced.TuneShadow(true, 0) &&
              !(balanced with { Mode = 0 }).TuneShadow(true, .2f) &&
              !(balanced with { Mode = 3 }).TuneShadow(true, .2f), "decorative shadows only");
        Check(balanced.Resolve(.36f, .36f, false) == (.36f, .36f), "no doubled outline");
        Check(balanced.Resolve(.03f, 0, false) == (.08f, 0f) && balanced.Resolve(0, 0, true) == (.08f, 0f), "no added border");
        var custom = new MonmusuMod.UiWeightSettings(3, 34, 27, 29, 22, 5);
        Check(custom.Resolve(.20f, .20f, false) == (.34f, .27f), "general custom");
        Check(custom.Resolve(.20f, .20f, true) == (.29f, .22f), "decorative custom");
        Check(custom.Resolve(.03f, 0, false) == (.05f, 0), "plain custom");
        Check((custom with { Mode = 2 }).Resolve(.26f, .26f, false) == (.40f, .36f), "strong");
        Check((custom with { Mode = 0 }).Resolve(.03f, 0, false) == (.03f, 0), "original");
    });
    Test("Gacha medal title swaps the exact item only and preserves its separator", () =>
    {
        const string title = "Canvas/Home_Gacha/ExtraPrizeView(Clone)/TextGroup/Text_Title";
        const string jp = "叡智の魔公と霜天の女王メダル";
        const string ko = "예지의 마공과 서리 하늘의 여왕 메달";
        string? K(string s) => s == jp ? ko : null;
        string? J(string s) => s == ko ? jp : null;
        foreach (var suffix in new[] { "：", " :", ": ", "　： " })
            foreach (var label in new[] { jp, ko })
                Check(UiDisplayText.FormattedLabel(title,label+suffix,K,J) == (jp+suffix,ko+suffix), "title");
        Check(UiDisplayText.FormattedLabel(title,ko+":",K,_ => null) == null, "ambiguous item");
        Check(UiDisplayText.FormattedLabel("Canvas/Other/TextGroup/Text_Title",jp+":",K,J) == null, "unrelated title");
        Check(UiDisplayText.FormattedLabel(title,jp+": 20",K,J) == null, "balance");
    });
    Test("Profile and skill templates follow F2 in both directions without swallowing markup", () =>
    {
        var pairs = new Dictionary<string, string> {
            ["名前： {0}"] = "이름: {0}", ["種族名： {0}"] = "종족명: {0}", ["エテジア"] = "에테지아",
            ["{0}専用武器"] = "{0} 전용 무기", ["クラスチェンジ{0}回目で開放"] = "클래스 체인지 {0}회째에 개방",
            ["準備時間 <color=#78F9D3>{0}</color>秒"] = "준비 시간 <color=#78F9D3>{0}</color>초"
        };
        var reverse = pairs.ToDictionary(p => p.Value, p => p.Key);
        (string, string)? Resolve(string path, string text) =>
            UiDisplayText.FormattedLabel(path, text, s => pairs.GetValueOrDefault(s), s => reverse.GetValueOrDefault(s));
        const string name = "Canvas/Story_Detail(Clone)/RightZone/Profile/ProfileNameText";
        const string cool = "Canvas/CoolTime/CoolTimeText";
        foreach (var s in new[] { "名前： エテジア", "이름: 에테지아", "이름: エテジア" })
            Check(Resolve(name, s) == ("名前： エテジア", "이름: 에테지아"), "profile pair");
        Check(Resolve("/UniqueWeapon_NameView/OwnerText", "에테지아 전용 무기") == ("エテジア専用武器", "에테지아 전용 무기"), "weapon");
        Check(Resolve(cool, "준비 시간 <color=#78F9D3>17</color>초") ==
            ("準備時間 <color=#78F9D3>17</color>秒", "준비 시간 <color=#78F9D3>17</color>초"), "colored timer");
        Check(Resolve("/SubSkillTextArea(Clone)/LockImage/Text", "クラスチェンジ2回目で開放") ==
            ("クラスチェンジ2回目で開放", "클래스 체인지 2회째에 개방"), "unlock");
        Check(Resolve(cool, "準備時間 <color=#78F9D3>?</color>秒") == null &&
              Resolve("/Other", "이름: 에테지아") == null && Resolve(name, "이름: ") == null, "not matching");
    });
    const string list = "Canvas/MissionListView/";
    const string missionRow = list + "CommonMissionScroll/ScrollView_Mission/Viewport/Mask/Content/Node(Clone)/";
    const string claim = "<cspace=0>受け<cspace=-2>取る", claimKo = "<cspace=0>받<cspace=-2>기";
    var missions = new MasterUiTranslations(new() { [claim] = claimKo },
        new() {
            ["message_data"] = new() { ["table[].message"] = new() {
                ["報酬:{0}"] = "보상:{0}", ["進行度:{0}/{1}"] = "진행도:{0}/{1}",
                ["{0}時間"] = "{0}시간", ["{0}分"] = "{0}분" } },
            ["wallet_template"] = new() { ["table[].wallet_name"] = new() {
                ["ランクEXP獲得"] = "랭크EXP획득", ["スタミナ回復"] = "스태미나회복",
                ["500万人記念花束"] = "500만 명 기념 꽃다발", ["スキップチケット"] = "건너뛰기 티켓",
                ["ゴールドコイン"] = "골드 코인", ["ビビ神社お守り"] = "비비 신사 부적",
                ["鍵"] = "열쇠", ["カギ"] = "열쇠" } }
        }, new() { SchemaVersion = 1, Tables = new() {
            ["message_data"] = new() { Class = "Message" }, ["wallet_template"] = new() { Class = "Wallet" } } }).Missions;
    Test("Event MP and daily MoP are distinct literal counters", () =>
    {
        string path = missionRow.Replace("CommonMissionScroll", "EventMissionScroll") + "Present";
        const string jp = "報酬:ビビ神社お守り×3000,MP×20", ko = "보상:비비 신사 부적×3000,MP×20";
        foreach (var value in new[] { jp, ko, "보상:ビビ神社お守り×3000,MP×20" })
            Check(missions.Resolve(path, value) == (jp, ko), value);
        Check(missions.Resolve(path, "報酬:スキップチケット×10,MP×20")?.Ko == "보상:건너뛰기 티켓×10,MP×20", "event ticket");
        Check(missions.Resolve(path, "報酬:MP×") == null && missions.Resolve(path, "報酬:mp×2") == null, "unverified counter");
    });
    Test("Mission rewards retain quantities and MoP across mixed or recycled rows", () =>
    {
        const string jp = "報酬:ランクEXP獲得×2000,スタミナ回復×50,MoP×10";
        const string ko = "보상:랭크EXP획득×2000,스태미나회복×50,MoP×10";
        foreach (var text in new[] { jp, ko, ko.Replace("스태미나회복","スタミナ回復"), jp.Replace("報酬","보상") })
            Check(missions.Resolve(missionRow+"Present", text) == (jp,ko), text);
        Check(missions.Resolve(missionRow+"Present", "보상:스태미나회복×1") == ("報酬:スタミナ回復×1","보상:스태미나회복×1"), "single");
        foreach (var text in new[] { "보상:열쇠×1", "보상:미확인×5", "報酬:MoP×", "報酬:MoP×10,", "報酬:MoP×-10" })
            Check(missions.Resolve(missionRow+"Present", text) == null, text);
        Check(missions.Resolve("Other/Present", ko) == null, "path");
    });
    Test("Event and nested mission rewards round-trip with the original names and amounts", () =>
    {
        const string events = list + "EventMissionScroll/ScrollView_Mission/Viewport/Mask/Content/Node(Clone)/";
        const string nested = list + "CommonMissionScroll/ScrollView_Mission/Viewport/Mask/Content/ScrollContent_MissionHierarchy(Clone)/MainContent/";
        foreach (var (path, jp, ko) in new[] {
            (events, "報酬:500万人記念花束×10", "보상:500만 명 기념 꽃다발×10"),
            (events, "報酬:スキップチケット×5", "보상:건너뛰기 티켓×5"),
            (nested, "報酬:ゴールドコイン×50000", "보상:골드 코인×50000") })
        {
            foreach (string text in new[] {jp, ko, "報酬:" + ko[3..]})
                Check(missions.Resolve(path+"Present", text) == (jp,ko), text);
            Check(missions.Resolve(path+"Progress","進行度:2/5") == ("進行度:2/5","진행도:2/5"), "progress");
            foreach (string other in new[] {path.Replace("(Clone)",""), path+"Icon/", path.Replace("MissionScroll","Unrelated")})
                Check(missions.Resolve(other+"Present", ko) == null, other);
            Check(missions.Resolve(path+"Present","보상:열쇠×3") == null, "ambiguous item");
        }
    });
    Test("Only live mission condition fields can request a row-specific original", () =>
    {
        foreach (string scroll in new[] { "CommonMissionScroll", "EventMissionScroll" })
        {
            string content = list + scroll + "/ScrollView_Mission/Viewport/Mask/Content/";
            foreach (string node in new[] { "Node(Clone)", "ScrollContent_MissionHierarchy(Clone)/MainContent",
                         "ScrollContent_MissionHierarchy(Clone)/ChildArea/ChildContent(Clone)" })
            {
                string path = content + node + "/Mission";
                Check(MissionLabels.IsConditionPath(path), path);
                Check(!MissionLabels.IsConditionPath(path.Replace("(Clone)", "")) &&
                      !MissionLabels.IsConditionPath(path.Replace(scroll, "Other")) &&
                      !MissionLabels.IsConditionPath(path + "/Image") &&
                      !MissionLabels.IsConditionPath(content + node + "/Present"), "out of scope " + path);
            }
        }
    });
    Test("Panel mission rows can request typed condition lookup outside the main list", () =>
    {
        Check(MissionLabels.IsConditionPath("Canvas/StartDash_Panel_Mission(Clone)/Content/ScrollView_Mission_Panel/Viewport/Mask/Content/Node(Clone)/Mission") &&
              !MissionLabels.IsConditionPath("Canvas/Panel/Title"), "panel");
    });
    Test("Mission source rows retain native typography without excluding live clones", () =>
    {
        foreach (string scroll in new[] { "CommonMissionScroll", "EventMissionScroll" })
        foreach (string node in new[] { "Node", "ScrollContent_MissionHierarchy" })
        {
            string root = list + scroll + "/ScrollView_Mission/Viewport/Mask/Content/" + node;
            string suffix = (node == "Node" ? "" : "/ChildArea/ChildContent") + "/Present_Btn/Image";
            Check(MissionLabels.IsRowTemplate(root + suffix), "source " + root);
            Check(!MissionLabels.IsRowTemplate(root + "(Clone)" + suffix), "live " + root);
        }
        Check(MissionLabels.IsClaimClone(missionRow + "Present_Btn/Image") &&
              !MissionLabels.IsClaimClone(missionRow + "Challenge_Btn/Image") &&
              !MissionLabels.IsRowTemplate(list + "All_Present_Btn/Image") &&
              !MissionLabels.IsRowTemplate("Other/ScrollView_Mission/Viewport/Mask/Content/Node/Present_Btn/Image"), "scope");
    });
    Test("Mission claim button restores exact spacing tags only on its own renderer", () =>
    {
        foreach (var row in new[] { missionRow, missionRow.Replace("CommonMissionScroll", "EventMissionScroll") })
        {
            string path = row + "Present_Btn/Image";
            foreach (var text in new[] { claim, claimKo, "받기" })
                Check(missions.Resolve(path, text) == (claim,claimKo), path + text);
            Check(!MissionLabels.IsClaimClone(path.Replace("Node(Clone)", "Node")) &&
                  !MissionLabels.IsClaimClone(path.Replace("Present_Btn", "Challenge_Btn")) &&
                  !MissionLabels.IsClaimClone(path + "/Child"), "wrong clone " + path);
        }
        Check(missions.Resolve(list+"All_Present_Btn/Image","받기") == null &&
              missions.Resolve(missionRow+"Present_Btn/Image","완료") == null, "wrong renderer or caption");
    });
    Test("Mission progress and countdown preserve digits in both directions", () =>
    {
        const string clock = list + "Time_Limit/Limit_Day/Frame/Day";
        foreach (var pair in new[] { ("7時間05分","7시간05분"), ("5分","5분"), ("1時間","1시간") })
            Check(missions.Resolve(clock,pair.Item1) == pair && missions.Resolve(clock,pair.Item2) == pair, "time");
        Check(missions.Resolve(missionRow+"Progress","진행도:2/5") == ("進行度:2/5","진행도:2/5") &&
              missions.Resolve(missionRow+"Progress","진행도:2/5/7") == null, "progress");
    });
    Test("Quest skip confirmation binds both languages and mixed arguments only for ticket plus stamina", () =>
    {
        const string path = "Page/Quest_StandbyDelegation(Clone)/WindowBase/Text_Explanation";
        const string jp = "<color=#FF454A>スキップチケット</color>と<color=#FF454A>スタミナ</color>を消費して\r\nクエストをスキップします。";
        const string ko = "<color=#FF454A>스킵 티켓</color>과 <color=#FF454A>스태미나</color>를 소비하여\r\n퀘스트를 건너뜁니다.";
        const string mixed = "<color=#FF454A>건너뛰기 티켓</color>과(와) <color=#FF454A>スタミナ</color>을(를) 소비하여\r\n퀘스트를 건너뜁니다.";
        var messages = new Dictionary<string,string> {
            [jp] = ko, ["スキップチケット"] = "건너뛰기 티켓", ["スタミナ"] = "스태미나",
            [jp.Replace("スキップチケット","{0}").Replace("スタミナ","{1}")] =
                mixed.Replace("건너뛰기 티켓","{0}").Replace("スタミナ","{1}")
        };
        (string,string)? Resolve(string body, string at = path) =>
            UiDisplayText.FormattedLabel(at,body,k => messages.GetValueOrDefault(k), _ => null);
        foreach (var body in new[] { jp, ko, mixed, mixed.Replace("スタミナ","스태미나"),
                                    jp.Replace("スキップチケット","건너뛰기 티켓") })
        {
            Check(Resolve(body) == (jp,ko), "F2 pair");
            Check(Resolve(body.Replace("\r",""),path.Replace("(Clone)","")) ==
                (jp.Replace("\r",""),ko.Replace("\r","")), "normalized newline");
        }
        Check(Resolve(mixed,"Other/WindowBase/Text_Explanation") == null &&
              Resolve(mixed.Replace("スタミナ","鍵")) == null &&
              Resolve(mixed.Replace("건너뛰기 티켓","別のチケット")) == null &&
              Resolve(mixed+"!") == null, "different costs or text");
        messages.Remove(jp);
        Check(Resolve(mixed) == null, "missing fixed translation");
    });
    Test("Title maintenance dialog binds the native product name and switches from either language", () =>
    {
        const string jp = "ただいまメンテナンスを行っております。\r\nメンテナンス中は「{0}」を\r\nプレイすることができません。\r\n\r\n詳細はお知らせをご確認下さい。";
        const string ko = "현재 점검 중입니다.\r\n점검 중에는 「{0}」을(를)\r\n플레이할 수 없습니다.\r\n\r\n자세한 내용은 공지를 확인해 주세요.";
        foreach (string newline in new[] { "\r\n", "\n" })
        {
            string Fill(string s) => s.Replace("{0}", "モンスター娘TDX").Replace("\r\n", newline);
            string original = Fill(jp), mixed = Fill(ko);
            string translated = mixed.Replace("モンスター娘TDX」을(를)", "몬스터 소녀 TD X」를");
            (string, string)? Resolve(string s) => UiDisplayText.FormattedLabel("Dialog/Text", s, key => key == jp ? ko : null, _ => null);
            foreach (string body in new[] { original, mixed, translated })
                Check(Resolve(body) == (original, translated), "maintenance round trip");
            Check(Resolve(mixed + "!") == null && Resolve(original.Replace("TDX", "TD")) == null &&
                  UiDisplayText.FormattedLabel("Dialog/Text", mixed, _ => null, _ => null) == null, "unrelated dialog");
        }
    });
    Test("Monthly pass modal retains its formatted clock and color when F2 changes language", () =>
    {
        const string jp = "現在開催中の<color=#ffff1e>マンスリーパス</color>が残り{1}で終了します。\r\nミッションからMoPの入手をお忘れないようご注意ください。";
        const string ko = "현재 개최 중인 <color=#ffff1e>월간 패스</color>가 앞으로 {1} 후 종료됩니다.\r\n미션에서 MoP를 잊지 말고 획득해 주세요.";
        foreach (var newline in new[] { "\n", "\r\n" })
        {
            string Format(string template) => template.Replace("{1}", "33:03").Replace("\r\n", newline);
            var pair = (Format(jp), Format(ko));
            foreach (string value in new[] { pair.Item1, pair.Item2 })
            {
                (string,string)? Resolve(string body) => UiDisplayText.FormattedLabel("Dialog/Text", body,
                    key => key == jp ? ko : null, _ => null);
                Check(Resolve(value) == pair && Resolve(value + "!") == null &&
                    Resolve(value.Replace("33:03", "33:90")) == null, "monthly pass clock");
            }
        }
    });
    Test("Deck tabs use the approved default label without rewriting custom names or inputs", () =>
    {
        const string tab = "DeckView_Main/RightZone/DeckObject/Tab/TeamName(Clone)/";
        string RenderTeam(string value, string path) => UiDisplayText.Render(value, path, key => key == "チーム{0}" ? "팀 {0}" : null);
        string? Lookup(string key) => key == "チーム{0}" ? "팀 {0}" : null;
        Check(UiDisplayText.MatchesLabel("チーム2", "팀 2", "Home/Page/" + tab + "Off/Text", Lookup) &&
              !UiDisplayText.MatchesLabel("팀 2", "팀 2", "Home/Page/" + tab + "Off/Text", Lookup) &&
              !UiDisplayText.MatchesLabel("チーム2", "팀 2", "Home/Page/Other/Text", Lookup), "reparent without reverse guessing");
        foreach (string state in new[] { "On/Text", "Off/Text" })
            for (int i = 1; i <= 5; ++i)
                Check(RenderTeam("チーム" + i, tab + state) == "팀 " + i, "formatted deck tab");
        foreach (string value in new[] { "チーム1改", "チーム02", "チーム0", "チーム6", "팀 3" })
            Check(RenderTeam(value, tab + "On/Text") == value, "custom name changed");
        Check(RenderTeam("チーム2", tab + "Input/Text") == "チーム2" &&
              RenderTeam("チーム2", "Profile/Off/Text") == "チーム2" &&
              UiDisplayText.Render("チーム2", tab + "Off/Text", _ => null) == "チーム2", "scope");
    });
    Test("Reparented quest labels validate the compact display only at the right destination", () =>
    {
        const string source = "推<cspace=1>奨<cspace=-0.6>ﾓﾝｽﾀｰ<cspace=1>娘<cspace=-2>L<cspace=4>v:";
        string? Lookup(string key) => key == source ? "권<cspace=1>장<cspace=-0.6> 몬스터<cspace=1> 소녀<cspace=-2>L<cspace=4>v:" : null;
        Check(UiDisplayText.MatchesLabel(source, "권장 Lv:", "Quest/Dialog/RecomDaughterLV/Title", Lookup) &&
              !UiDisplayText.MatchesLabel(source, "권장 Lv:", "Quest/Other/Title", Lookup) &&
              !UiDisplayText.MatchesLabel(source, "권장 Lv:", "Quest/Dialog/RecomDaughterLV/Title", _ => null), "compact title");
    });
    Test("News titles are scoped and must match the entire headline", () =>
    {
        const string headline = "ガチャ更新のお知らせ";
        Check(UiDisplayText.FormattedLabel("Page/News_List/Title", headline, _=>null, _=>null)
            == (headline,"뽑기 갱신 안내"), "news");
        Check(UiDisplayText.FormattedLabel("Page/News_List/Title", headline+"！", _=>null, _=>null) == null
            && UiDisplayText.FormattedLabel("Page/Other/Title",headline,_=>null,_=>null) == null, "changed and unrelated");
    });
    Test("Secret quest F2 preserves ranks and clickable deployment requirements", () =>
    {
        var pairs = new Dictionary<string,string> {
            ["ハイスコア : {0}"]="최고 점수: {0}", ["順位 : 上位{0}％"]="순위: 상위 {0}％",
            ["【{0}】タイプボーナス"]="【{0}】 타입 보너스", ["{0}のみ出撃可能"]="{0}만 출격 가능", ["魔獣"]="마수" };
        var reverse = pairs.ToDictionary(p => p.Value,p => p.Key);
        const string page = "Page/Quest_Secret_Main/Main/Text";
        const string link = "<color=yellow><link=\"123\">";
        foreach (var (jp,ko) in new[] { ("ハイスコア : -","최고 점수: -"), ("ハイスコア : 15,200","최고 점수: 15,200"),
            ("順位 : 上位-％","순위: 상위 -％"), ("【魔獣】タイプボーナス","【마수】 타입 보너스"),
            (link+"魔獣</link></color>のみ出撃可能", link+"마수</link></color>만 출격 가능") })
            foreach (var value in new[]{jp,ko})
                Check(UiDisplayText.FormattedLabel(page,value,s=>pairs.GetValueOrDefault(s),
                    s=>reverse.GetValueOrDefault(s)) == (jp,ko),value);
    });
    Test("The scenario return button does not rename shared title labels", () =>
    {
        const string button = "Canvas-AdvUI/Config/Buttons/Button-BackTitle/Label";
        Check(UiDisplayText.ContextLabel("タイトル", "제목", button) == "타이틀로", "scenario button");
        Check(UiDisplayText.ContextLabel("タイトル", "제목", "Help/Title/Label") == "제목", "shared title");
        Check(UiDisplayText.ContextLabel("タイトル", "제목", null) == "제목", "missing path");
        Check(UiDisplayText.ContextLabel("タイトル", "시작 화면", button) == "시작 화면", "newer translation");
    });
    Test("Approved UI countdown and count templates are bound only to observed renderers", () =>
    {
        string? Translate(string key) => key switch
        {
            "あと {0}日" => "{0}일 남음", "あと {0:00}:{1:00}" => "남은 시간 {0:00}:{1:00}",
            "{0}章" => "{0}장", "あと{0}体で" => "{0}마리 남음", "所持数：{0}" => "보유 수: {0}",
            _ => null
        };
        string timer = "Home_Home(Clone)/UI/LeftMenu/ShopButtonRoot/GridParent/Grid1/HomeSugorokuEventButton/Period";
        Check(UiDisplayText.Render("あと 02:04", timer, Translate) == "남은 시간 02:04", "clock padding lost");
        Check(UiDisplayText.Render("あと 04日", timer, Translate) == "04일 남음", "day count lost");
        Check(UiDisplayText.Render("あと 04日", timer, _ => null) == "あと 04日", "unapproved template used");
        Check(UiDisplayText.Render("あと 02:04", "Name/Period", Translate) == "あと 02:04", "unrelated clock changed");
        Check(UiDisplayText.Render("12章", "Quest_Story/LeftZone/Section(Clone)/On/Text", Translate) == "12장", "chapter");
        Check(UiDisplayText.Render("あと123体で", "event_back/SelfTotalKillScore/Image/FirstText", Translate) == "123마리 남음", "count");
        Check(UiDisplayText.Render("所持数：2,500", "SubSkillRecipeBanner/PossText/NumText", Translate) == "보유 수: 2,500", "amount");
    });
    Test("Resolve renumbered preload iterators and reject ambiguous owners", () =>
    {
        Check(PreloadResolver.Resolve(typeof(ManagerFixture), "Preload") == typeof(ManagerFixture._Preload_d__901),
            "must bind by owner and signature, independently of the generated number");
        foreach (string method in new[] { "Missing", "Invalid", "Ambiguous" })
        {
            try { PreloadResolver.Resolve(typeof(ManagerFixture), method); }
            catch (MissingMethodException) { continue; }
            throw new Exception("Unexpected match for " + method);
        }
    });
    Test("Null TMP buffers, scoped dates and compact labels", () =>
    {
        Check(!UiDisplayText.ContainsHangul(null) && !UiDisplayText.ContainsHangul("123") && UiDisplayText.ContainsHangul("가"), "null/numeric buffer");
        string? Translate(string s) => s == "{0}日まで" ? "{0}일까지" : null;
        string pass = "Home/SeasonPassButton/RemainDate/Remain";
        Check(UiDisplayText.Render("28日まで", pass, Translate) == "28일까지", "approved date template");
        Check(UiDisplayText.Render("28日まで", "UserName", Translate) == "28日まで", "unrelated text changed");
        Check(UiDisplayText.Render("28日まで", pass, _ => null) == "28日まで", "unreviewed template invented");
        Check(UiDisplayText.Render("2026年1月6日", "List/BattleLogBanner(Clone)/TopArea/Date", Translate) == "2026-01-06", "record date");
        Check(UiDisplayText.Render("진행도\n", "Quest_Daily/SectionLong(Clone)/On/ProgressText", Translate) == "진행\n", "daily quest prefab variant missed");
        Check(UiDisplayText.Render("권<cspace=1>장<cspace=-0.6> 몬스터<cspace=1> 소녀<cspace=-2>L<cspace=4>v:", "Dialog/RecomDaughterLV/Title", Translate) == "권장 Lv:", "JP spacing retained in compact caption");
    });
    Test("Executable dates survive stale CDN and unsupported collections are reported", () =>
    {
        var source = JsonNode.Parse("{\"table\":[{\"message\":\"yyyy/MM/dd\"},{\"message\":\"名前\"}]}")!;
        var translations = new MasterUiTranslations(new(), new() { ["message_data"] = new() {
            ["table[].message"] = new() { ["yyyy/MM/dd"] = "yyyy/MM/dd 형식", ["名前"] = "이름" } } },
            new() { SchemaVersion = 1, Tables = new() { ["message_data"] = new() { Class = "Game.Table" } } });
        Check(translations.ApplyMaster("message_data", "Game.Table", new JsonMasterNode(source)) == 1, "format applied or prose skipped");
        Check(source["table"]![0]!["message"]!.GetValue<string>() == "yyyy/MM/dd", "executable format changed");
        int warnings = 0;
        translations.ApplyMaster("message_data", "Game.Table", new JsonMasterNode(JsonNode.Parse("{\"table\":{}}")!), _ => warnings++);
        Check(warnings == 1, "unsupported collection silently ignored");
        Check(UiDisplayText.IsDateFormat("yyyy/MM/dd") && UiDisplayText.IsDateFormat("HH:mm:ss") && !UiDisplayText.IsDateFormat("HP") && !UiDisplayText.IsDateFormat("yyyy/MM/dd 형식"), "format classification");
    });
    Test("Status prefix preserves tags, colon and translated ability suffix", () =>
    {
        string? Translate(string s) => s == "種族特性" ? "종족 특성" : null;
        Check(UiDisplayText.TribePrefix("種族特性：", Translate) == "종족 특성：", "serialized prefix");
        Check(UiDisplayText.TribePrefix("<b>種族特性</b> : 대지의 용맥", Translate) == "<b>종족 특성</b> : 대지의 용맥", "markup/suffix");
        Check(UiDisplayText.TribePrefix("種族特性外", Translate) == "種族特性外", "partial word changed");
        Check(UiDisplayText.TribePrefix("종족 특성：", Translate) == "종족 특성：", "not idempotent");
        Check(UiDisplayText.TribePrefix("種族特性：", _ => null) == "種族特性：", "no approved translation");
    });
    Test("Compact weapon caption is limited to its fixed-width renderer", () =>
    {
        string path = "Canvas/Unit_StatusView/Class/WeaponTypeNameBase/WeaponTypeNameTitle";
        Check(UiDisplayText.CompactWeapon("무기 종류 :", path) == "무기 :", "caption not shortened");
        Check(UiDisplayText.CompactWeapon("무기 종류 :", path + "/WeaponTypeNameText") == "무기 종류 :", "value changed");
        Check(UiDisplayText.CompactWeapon("무기 종류 :", "OtherScreen") == "무기 종류 :", "unrelated text changed");
        Check(UiDisplayText.CompactWeapon("무기 :", path) == "무기 :", "corrected CDN changed");
    });
    WritePackage(root);
    {
        byte[] png = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jY9sAAAAASUVORK5CYII=");
        string digest = TranslationPackage.Hash(png);
        var image = new ImageEntry { Id = "sample", Kind = "sprite", Name = "repeated-name", Width = 1, Height = 1,
            File = "images/" + digest + ".png", Sha256 = digest, Bytes = png.Length,
            SourceIds = new[] { "source:1" }, ContextSuffixes = new[] { "Gallery/Label" },
            SourceTextures = new[] { new ImageTextureIdentity { Name = "sactx-0-2048x2048-BC7-Common-abcd1234", Width = 2048, Height = 2048 } },
            Jp = "原文", Ko = "번역", ReviewStatus = "reviewed", ReviewId = "test-review" };
        var images = new ImageCatalog { Schema = "monmusu-images-v1", Entries = new() { image } };
        byte[] CatalogBytes() => JsonSerializer.SerializeToUtf8Bytes(images, jsonOptions);
        Test("Legacy samples never authorize texture replacements or publication", () =>
        {
            var local = ImageCatalog.Parse(CatalogBytes());
            var item = local.Entries.Single();
            item.ReviewStatus = "local_visual_review_passed";
            item.ContextSuffixes = Array.Empty<string>();
            item.Kind = "texture";
            item.SourceRgba = new byte[32 * 16 * 4];
            var bytes = JsonSerializer.SerializeToUtf8Bytes(local);
            Throws(() => ImageCatalog.Parse(bytes));
            var selected = ImageCatalog.Parse(bytes, localPreview: true);
            Check(selected.Match("texture", item.Name, 1, 1, "Menu", item.SourceTextures[0].Name, 2048, 2048) == null,
                "legacy sample permitted a texture");
        });
        Test("Local v2 requires exact art, geometry, path and a unique Korean result", () =>
        {
            var draft = ImageCatalog.Parse(CatalogBytes());
            draft.Schema = "monmusu-images-v2";
            draft.AssetVersion = "test";
            var item = draft.Entries.Single();
            var source = item.SourceTextures.Single();
            source.Region = new[]{50,70,1,1,0,0,0};
            source.Digests = new[]{new string('a',64), new string('b',64)};
            source.Evidence = "fixture";
            byte[] Serialize() => JsonSerializer.SerializeToUtf8Bytes(draft);
            Throws(() => ImageCatalog.Parse(Serialize()));
            var c = ImageCatalog.Parse(Serialize(), true);
            const string future = "sactx-0-2048x2048-BC7-Common-01234567";
            ImageDecision Pick(string? digest, string texture = future, int x = 1, string path = "Canvas/Gallery/Label")
                => c.Choose("sprite",item.Name,1,1,path,texture,2048,2048,new ImageRegion(x,70,1,1,0,0,0),digest,out _);
            string ok = source.Digests[0];
            Check(Pick(null) == ImageDecision.Pending && Pick(ok) == ImageDecision.Accepted &&
                  Pick(source.Digests[1]) == ImageDecision.Accepted, "exact variant moved");
            Check(Pick(ok, source.Name) == ImageDecision.Mismatch && Pick(ok, source.Name, 50) == ImageDecision.Accepted,
                  "known atlas coordinates");
            Check(Pick(ok,"other") == ImageDecision.Mismatch && Pick(new string('0',64)) == ImageDecision.Mismatch &&
                  Pick(ok, path:"Shop/Label") == ImageDecision.Context, "unsafe match");
            JsonElement Policy(string png) => JsonSerializer.SerializeToElement(new {
                schema = "common-fixed-v1", @fixed = new Dictionary<string, object> {
                    [item.Name] = new { id = item.Id, review = item.ReviewId, png, width = 1, height = 1,
                        context = item.ContextSuffixes, shape = new[]{1,1,0,0,0} }
                }});
            draft.CommonPolicy = Policy(item.Sha256);
            c = ImageCatalog.Parse(Serialize(), true);
            Check(c.FixedCommonCount == 1 && Pick(null) == ImageDecision.Accepted &&
                  Pick(null, source.Name, 50) == ImageDecision.Pending && Pick(null, source.Name) == ImageDecision.Mismatch &&
                  Pick(null, path:"Shop/Label") == ImageDecision.Context && Pick(null,"other") == ImageDecision.Mismatch &&
                  Pick(null, x:2048) == ImageDecision.Mismatch && Pick(new string('0',64)) == ImageDecision.Mismatch,
                  "fixed Common leaked outside policy");
            foreach (var revoked in new JsonElement?[] { null, Policy(new string('0',64)), JsonSerializer.SerializeToElement(new { broken = true }) })
            {
                draft.CommonPolicy = revoked;
                c = ImageCatalog.Parse(Serialize(), true);
                Check(Pick(null) == ImageDecision.Pending && Pick(ok) == ImageDecision.Accepted, "revocation lost strict fallback");
            }
            draft.CommonPolicy = Policy(item.Sha256);
            c = ImageCatalog.Parse(Serialize(), true);
            var second = ImageCatalog.Parse(Serialize(), true).Entries.Single();
            second.Sha256 = new string('d',64);
            c.Entries.Add(second);
            Check(Pick(null) == ImageDecision.Pending && c.FixedCommonCount == 0, "ambiguous pin");
            Check(Pick(ok) == ImageDecision.Ambiguous, "conflicting Korean results");
            source.Region[0] = 2048;
            Throws(() => ImageCatalog.Parse(Serialize(), true));
            source.Region = null;
            source.Digests = null;
            source.Evidence = "pinned-atlas";
            Throws(() => ImageCatalog.Parse(Serialize(), true));
        });
        Test("Image reads are lazy and shared, with budget eviction and isolated corrupt payloads", () =>
        {
            var file = new FileEntry { Path = image.File, Sha256 = digest };
            var local = new ImagePackage("not-installed", images, new[] { file });
            int calls = 0;
            local.PayloadReader = (descriptor, token) =>
            {
                Interlocked.Increment(ref calls);
                return Task.FromResult(png);
            };
            var cache = new ImageReads(local, budget: 1);
            var first = cache.RequestBytes(image)!;
            Check(first == cache.RequestBytes(image), "duplicated read");
            Check(first.GetAwaiter().GetResult() == png && calls == 1, "lazy read failed");
            cache.Trim();
            local.PayloadReader = (_, _) => Task.FromResult(new byte[9]);
            Throws(() => cache.RequestBytes(image)!.GetAwaiter().GetResult());
            cache.Trim();
            local.PayloadReader = (_, _) => Task.FromResult(png);
            Check(cache.RequestBytes(image)!.GetAwaiter().GetResult() == png, "failure persisted");
        });
        Test("Image selectors distinguish repeated names by component and original texture", () =>
        {
            var c = ImageCatalog.Parse(CatalogBytes());
            Check(c.Match("sprite", image.Name, 1, 1, "Canvas/Gallery/Label", "sactx-0-2048x2048-BC7-Common-abcd1234", 2048, 2048) != null, "valid target missed");
            Check(c.Match("sprite", image.Name, 1, 1, "Canvas/Shop/Label", "sactx-0-2048x2048-BC7-Common-abcd1234", 2048, 2048) == null, "wrong screen matched");
            Check(c.Match("sprite", image.Name, 1, 1, "Canvas/Gallery/Label", "new-atlas", 2048, 2048) == null, "new source revision matched");
            c.Entries.Add(new ImageEntry { Id = "conflict", Kind = image.Kind, Name = image.Name, Width = 1, Height = 1,
                ContextSuffixes = image.ContextSuffixes, SourceTextures = image.SourceTextures });
            Check(c.Match("sprite", image.Name, 1, 1, "Canvas/Gallery/Label", "sactx-0-2048x2048-BC7-Common-abcd1234", 2048, 2048) == null, "ambiguous target selected");
        });
        Test("Image content drift, wrong dimensions and unreviewed catalogs are rejected", () =>
        {
            Check(image.Matches(png), "valid PNG rejected");
            byte[] changed = (byte[])png.Clone(); changed[^1] ^= 1;
            Check(!image.Matches(changed), "modified PNG accepted");
            image.Width = 2; Check(!image.Matches(png), "wrong canvas accepted"); image.Width = 1;
            image.ReviewStatus = "pending"; Throws(() => ImageCatalog.Parse(CatalogBytes())); image.ReviewStatus = "reviewed";
            string file = image.File; image.File = "../escape.png"; Throws(() => ImageCatalog.Parse(CatalogBytes())); image.File = file;
        });
        Directory.CreateDirectory(Path.Combine(root, "images"));
        File.WriteAllBytes(Path.Combine(root, image.File), png);
        File.WriteAllBytes(Path.Combine(root, "images.json"), CatalogBytes());
        var manifest = TranslationPackage.ReadManifest(File.ReadAllBytes(Path.Combine(root, "manifest.json")));
        manifest.Images = new() { Path = "images.json", Sha256 = TranslationPackage.Hash(CatalogBytes()) };
        manifest.ImageFiles.Add(new() { Path = image.File, Sha256 = digest });
        File.WriteAllBytes(Path.Combine(root, "manifest.json"), JsonSerializer.SerializeToUtf8Bytes(manifest, jsonOptions));
        EditionTests.Run(Test, root);
        Test("Battle proof is scoped to active keys, exact bytes, revision, catalog and packed region", () =>
        {
            string data = Path.Combine(root, "battle-proof");
            string hash = new('b', 32);
            string path = BattleBundleProof.Battle;
            string folder = Path.Combine(data, "Caches", hash + path[..32], hash);
            Directory.CreateDirectory(folder);
            byte[] bytes = { 1, 2, 3 };
            string sha = TranslationPackage.Hash(bytes);
            File.WriteAllBytes(Path.Combine(folder, "__data"), bytes);
            var bundle = new BattleBundleProof.Bundle(path, hash, bytes.Length);
            var source = new ImageTextureIdentity { Name = "sactx-0-Battle-deadbeef", Width = 32, Height = 32,
                Evidence = "battle:old:" + sha + ":-42", Region = new[] { 1, 2, 8, 8, 0, 0, 0 } };
            var entry = new ImageEntry { Name = "button", Kind = "sprite", Width = 8, Height = 8,
                SourceIds = new[] { sha + ":000010_-42" }, SourceTextures = new[] { source } };
            var catalog = new ImageCatalog { Schema = "monmusu-images-v2", AssetVersion = "old", Entries = new() { entry } };
            BattleBundleProof Verify(params BattleBundleProof.Bundle[] list) =>
                BattleBundleProof.Verify(data, "new", catalog, list, _ => {});
            bool Match(BattleBundleProof? proof, string active = "new", int x = 1) =>
                catalog.Choose("sprite", "button", 8, 8, "", source.Name, 32, 32, new(x, 2, 8, 8, 0, 0, 0),
                    null, out _, active, proof) == ImageDecision.Accepted;
            var valid = Verify(bundle);
            Check(Match(null, "old") && !Match(null) && Match(valid), "version/verified fallback");
            Check(!Match(valid, "newer") && !Match(valid, x: 2), "revision/region");
            Check(!Match(Verify()) && !Match(Verify(bundle, bundle)) &&
                !Match(Verify(bundle with { Hash = new string('e', 32) })) &&
                !Match(Verify(bundle with { Size = 2 })), "missing, stale or ambiguous file key");
            entry.SourceIds = new[] { sha + ":000010_42" };
            Check(!Match(Verify(bundle)), "sprite id changed");
            entry.SourceIds = new[] { sha + ":000010_-42" };
            File.WriteAllBytes(Path.Combine(folder, "__data"), new byte[] { 1, 2, 4 });
            Check(!Match(Verify(bundle)), "same-size content drift");
            File.WriteAllBytes(Path.Combine(data, "sharedassets1.assets"), bytes);
            entry.SourceIds = new[] { sha + ":-42" };
            Check(Match(Verify()), "builtin source");
            Check(!Verify(bundle).Retryable, "permanent hash mismatch should wait for a key change");
            Check(Verify(bundle with { Hash = new string('c', 32) }).Retryable, "missing file must retry");
            File.WriteAllBytes(Path.Combine(data, "sharedassets1.assets.resS"), bytes);
            Check(!Match(Verify()), "stream ignored");
        });
        Test("Image publication joins the verified package and an interrupted catalog download keeps active version", () =>
        {
            Check(TranslationPackage.Load(root).Images!.Catalog.Entries.Count == 1, "images not loaded");
            string cache = Path.Combine(root, "image-cache");
            using (var client = new HttpClient(new LocalHandler(root)))
                PackageCache.RefreshAsync(client, new Uri("https://example.invalid/"), cache, CancellationToken.None).GetAwaiter().GetResult();
            string active = File.ReadAllText(Path.Combine(PackageCache.StateRoot(cache, new Uri("https://example.invalid/")), "active.txt"));
            // The catalog must be available before activation. Individual PNGs are lazy.
            image.ReviewId = "changed-catalog";
            var changedCatalog = CatalogBytes();
            File.WriteAllBytes(Path.Combine(root, "images.json"), changedCatalog);
            manifest.Images!.Sha256 = TranslationPackage.Hash(changedCatalog);
            manifest.ImageFiles = new() { new() { Path = image.File, Sha256 = image.Sha256 } };
            File.WriteAllBytes(Path.Combine(root, "manifest.json"), JsonSerializer.SerializeToUtf8Bytes(manifest, jsonOptions));
            using (var client = new HttpClient(new LocalHandler(root, "images.json")))
            {
                bool failed = false;
                try { PackageCache.RefreshAsync(client, new Uri("https://example.invalid/"), cache, CancellationToken.None).GetAwaiter().GetResult(); }
                catch (HttpRequestException) { failed = true; }
                Check(failed && File.ReadAllText(Path.Combine(PackageCache.StateRoot(cache, new Uri("https://example.invalid/")), "active.txt")) == active, "interrupted image set became active");
            }
            Check(PackageCache.LoadPreferred(root, cache, new Uri("https://example.invalid/"), _ => { }, false).Images!.Catalog.Entries.Count == 1, "complete image cache unavailable");
        });
        WritePackage(root);
    }
    var package = TranslationPackage.Load(root);
    Test("Duplicate JP remains row-specific", () => Check(package.Match("exact-grid ", 1, 1, document.Rows[0].SourceCells).Translation != package.Match("exact-grid ", 2, 2, document.Rows[1].SourceCells).Translation, "collapsed duplicate JP"));
    Test("HOLD remains original and pending row has no lookup", () =>
    {
        Check(package.Match("exact-grid ", 3, 3, document.Rows[2].SourceCells).Kind == MatchKind.Hold, "HOLD not retained");
        Check(package.Match("exact-grid ", 4, 4, document.Rows[0].SourceCells).Kind == MatchKind.Missing, "pending row translated");
    });
    Test("Exact grid name including trailing space", () => Check(package.Match("exact-grid", 1, 1, document.Rows[0].SourceCells).Kind == MatchKind.Missing, "normalized scene"));
    Test("Header reorder or missing header cannot target a wrong cell", () =>
    {
        Check(package.HeadersMatch("exact-grid ", _ => document.Headers[0].Columns), "original header rejected");
        Check(!package.HeadersMatch("exact-grid ", _ => new[] { "Command", "Text", "Arg1", "Voice" }), "reordered header accepted");
        Check(!package.HeadersMatch("exact-grid ", _ => null), "missing header accepted");
    });
    Test("Changed command/speaker/voice and shifted row are rejected", () =>
    {
        foreach (int cell in new[] { 0, 1, 3 })
        {
            var source = (string[])document.Rows[0].SourceCells.Clone(); source[cell] = "changed";
            Check(package.Match("exact-grid ", 1, 1, source).Kind == MatchKind.SourceMismatch, "changed control accepted");
        }
        Check(package.Match("exact-grid ", 1, 2, document.Rows[0].SourceCells).Kind == MatchKind.SourceMismatch, "shifted row accepted");
    });
    Test("Repeated initialization is idempotent", () =>
    {
        var source = (string[])document.Rows[0].SourceCells.Clone(); source[2] = document.Rows[0].Ko!;
        Check(package.Match("exact-grid ", 1, 1, source).Kind == MatchKind.AlreadyApplied, "double apply");
    });
    Test("Markup quotes and variable/newline order", () =>
    {
        Check(ControlTokens.Read("<x value='a>b'>JP</x>\n$NAME\\n{0}%s■").SequenceEqual(ControlTokens.Read("<x value='a>b'>KO</x>\n$NAME\\n{0}%s■")), "token parsing");
        Throws(() => ControlTokens.Read("<b"));
        document.Rows[0].Ko = "<b>잘못</b>$NAME\n"; WritePackage(root); Throws(() => TranslationPackage.Load(root));
        document.Rows[0].Ko = "<b>첫째</b>\n$NAME"; WritePackage(root);
    });
    Test("Unreviewed/invalid HOLD data cannot load", () =>
    {
        document.Rows[0].ReviewStatus = "pending"; WritePackage(root); Throws(() => TranslationPackage.Load(root));
        document.Rows[0].ReviewStatus = "reviewed"; document.Rows[2].Ko = "가짜"; WritePackage(root); Throws(() => TranslationPackage.Load(root));
        document.Rows[2].Ko = null; WritePackage(root);
    });
    Test("Checksums and package path traversal", () =>
    {
        File.AppendAllText(Path.Combine(root, "names.json"), " "); Throws(() => TranslationPackage.Load(root)); WritePackage(root);
        foreach (string path in new[] { "../outside", "C:/outside", "novels/../../outside", "novels\\outside", "/absolute" }) Throws(() => TranslationPackage.ResolvePath(root, path));
    });
    Test("Exact name mappings", () => Check(package.TranslateName("人物") == "인물" && package.TranslateName("人物 ") == null, "names normalized"));
    var masterUi = new MasterUiTranslations(new() { ["確認"] = "확인" },
        new() { ["sample"] = new() { ["table[].name"] = new() { ["名前1"] = "이름1" },
                                       ["groups[].labels[]"] = new() { ["確認"] = "확인" } } },
        new() { SchemaVersion = 1, Tables = new() { ["sample"] = new() { Class = "Game.Table" } } });
    Test("F2 restores exact common header titles independently of homonymous menu labels", () =>
    {
        const string header = "Page/HeaderTitleCommon(Clone)/Text";
        var labels = new MasterUiTranslations(new() { ["ミッションパス"] = "미션 패스", ["能力値"] = "능력치" },
            new() { ["header_message_data"] = new() { ["table[].title"] = new() {
                ["ﾐｯｼｮﾝﾊﾟｽ"] = "미션 패스", ["ﾏﾝｽﾘｰﾊﾟｽ"] = "월간 패스", ["ステータス"] = "능력치",
                ["同名"] = "동일", ["同じ"] = "동일" } } },
            new() { SchemaVersion = 1, Tables = new() { ["header_message_data"] = new() { Class = "Game.Header" } } });
        Check(labels.HeaderSource(header, "미션 패스") == "ﾐｯｼｮﾝﾊﾟｽ" &&
              labels.HeaderSource(header, "월간 패스") == "ﾏﾝｽﾘｰﾊﾟｽ" &&
              labels.HeaderSource(header, "능력치") == "ステータス", "wrong title");
        Check(labels.HeaderSource(header, "동일") == null && labels.HeaderSource("Menu/Text", "미션 패스") == null &&
              masterUi.HeaderSource(header, "미션 패스") == null, "ambiguous or unrelated title");
    });
    Test("UI exact never uses substring or trims source", () =>
    {
        Check(masterUi.TranslateUi("確認") == "확인", "UI exact missing");
        Check(masterUi.TranslateUi("確認 ") == null && masterUi.TranslateUi("確認する") == null, "UI used partial lookup");
    });
    Test("Master exact class and field scope preserves IDs and unrelated text", () =>
    {
        var data = JsonNode.Parse("{\"table\":[{\"id\":7,\"name\":\"名前1\",\"other\":\"名前1\"},{\"id\":8,\"name\":\"changed\"}],\"groups\":[{\"labels\":[\"確認\",\"other\"]}]}")!;
        Check(masterUi.ApplyMaster("sample", "Wrong.Class", new JsonMasterNode(data)) == 0, "wrong master class translated");
        Check(masterUi.ApplyMaster("sample", "Game.Table", new JsonMasterNode(data)) == 2, "nested array fields not applied");
        Check(data["table"]![0]!["id"]!.GetValue<int>() == 7 && data["table"]![0]!["other"]!.GetValue<string>() == "名前1" &&
            data["table"]![1]!["name"]!.GetValue<string>() == "changed", "master unrelated data changed");
        Check(masterUi.ApplyMaster("sample", "Game.Table", new JsonMasterNode(data)) == 0, "master reentry applied twice");
    });
    Test("Master identifiers and UI control/number changes are rejected", () =>
    {
        Check(MasterUiTranslations.Structural("table[].id") && MasterUiTranslations.Structural("table[].scenario_name"), "identifier accepted");
        Throws(() => MasterUiTranslations.ValidatePair("<b>残り2</b>\n{0}", "<b>남음3</b>\n{0}"));
        Throws(() => MasterUiTranslations.ValidatePair("<b>残り2</b>\n{0}", "남음2\n{0}"));
        MasterUiTranslations.ValidatePair("<b>残り2</b>\n{0}", "<b>남음2</b>\n{0}");
    });
    passed += CacheTests.Run(root);

    if (args.Length >= 1)
    {
        var actual = TranslationPackage.Load(Path.GetFullPath(args[0]));
        Test("Exported approved package loads", () => Check(actual.RowCount > 0, "empty actual package"));
        if (actual.Manifest.UsingV2)
            Test("All published v2 images pass runtime checks", () =>
            {
                var images = actual.Images!;
                var unique = images.Catalog.Entries.GroupBy(e => e.File).ToArray();
                Check(unique.Length == actual.Manifest.ImageFiles.Count && unique.Length > 0, "image coverage");
                foreach (var group in unique)
                    images.ReadAsync(group.First(), CancellationToken.None).GetAwaiter().GetResult();
            });
        if (actual.Manifest.UsingV2)
            Test("CDN v2 startup is lazy, caches one requested PNG and rejects legacy downgrade", () =>
            {
                string path = Path.GetFullPath(args[0]);
                string cache = Path.Combine(root, "published-cache");
                var uri = new Uri("https://example.invalid/");
                var requests = new List<string>();
                var token = CancellationToken.None;
                using var client = new HttpClient(new LocalHandler(path));
                var staged = PackageCache.RefreshAsync(client, uri, cache, token, requests.Add).GetAwaiter().GetResult();
                var image = staged.Images!.Catalog.Entries.First();
                Check(!requests.Any(x => x.Contains(".png") || x.Contains("novels/")), "startup fetched lazy payloads");
                staged.Images.PayloadReader = (entry, ct) => PackageCache.ReadFileAsync(entry, staged.RootDirectory,
                    cache, client, uri, ct, requests.Add, materialize: false);
                for (int i = 0; i < 2; i++) staged.Images.ReadAsync(image, token).GetAwaiter().GetResult();
                Check(requests.Count(x => x.Contains("MM_CDN_REQUEST") && x.Contains(".png")) == 1, "PNG not reused");
                var old = JsonNode.Parse(File.ReadAllBytes(Path.Combine(path, "manifest.json")))!.AsObject();
                old.Remove("artwork_v2");
                Directory.CreateDirectory(Path.Combine(root, "legacy"));
                File.WriteAllText(Path.Combine(root, "legacy/manifest.json"), old.ToJsonString());
                using var legacy = new HttpClient(new LocalHandler(Path.Combine(root, "legacy")));
                Throws(() => PackageCache.RefreshAsync(legacy, uri, cache, token, current: staged).GetAwaiter().GetResult());
                Check(File.ReadAllText(Path.Combine(PackageCache.StateRoot(cache, uri), "active.txt")).Trim() == staged.Identity, "lost v2 pointer");
            });
        Test("All exported scenes load lazily with exact source and per-row HOLD", () =>
        {
            var common = TranslationPackage.Load(Path.GetFullPath(args[0]), false);
            Check(common.RowCount == 0, "common startup parsed Novel rows");
            int translated = 0, held = 0;
            foreach (var entry in common.Manifest.Scenarios)
            {
                var bytes = File.ReadAllBytes(TranslationPackage.ResolvePath(args[0], entry.Path));
                var document = TranslationPackage.Parse<ReviewedNovel>(bytes);
                var scene = common.WithNovel(entry, bytes);
                foreach (var row in document.Rows)
                {
                    var header = document.Headers.Single(h => h.GridIndex == row.GridIndex && h.HeaderRow == row.HeaderRow);
                    var match = scene.Match(header.GridName, row.RowIndex, row.SerializedRowIndex ?? 0, row.SourceCells);
                    Check(match.Kind == (row.Hold == true ? MatchKind.Hold : MatchKind.Apply), "actual lazy row mismatch: " + row.RowId);
                    if (row.Hold == true) { Check(match.Translation == null, "actual HOLD changed text"); held++; }
                    else translated++;
                }
            }
            Check(translated + held == actual.RowCount, "lazy/eager row coverage differs");
            Console.WriteLine($"ACTUAL scenes={common.Manifest.Scenarios.Count} translated={translated} hold={held} names={common.NameCount}");
        });
        if (args.Length >= 2)
        {
            var book = JsonNode.Parse(File.ReadAllBytes(args[1]))!.AsObject();
            var before = JsonNode.Parse(book.ToJsonString())!;
            int applied = 0, already = 0, changedCells = 0;
            foreach (var grid in book["importGridList"]!.AsArray())
            {
                string gridName = grid!["name"]!.GetValue<string>();
                var rows = grid["rows"]!.AsArray();
                if (actual.HasGrid(gridName)) Check(actual.HeadersMatch(gridName,
                    i => rows[i]!["strings"]!.AsArray().Select(x => x!.GetValue<string>()).ToArray()), "actual book header mismatch");
                for (int index = 0; index < rows.Count; index++)
                {
                    var row = rows[index]!; var array = row["strings"]!.AsArray();
                    string[] values = array.Select(x => x!.GetValue<string>()).ToArray();
                    var match = actual.Match(gridName, index, row["rowIndex"]!.GetValue<int>(), values);
                    if (match.Kind != MatchKind.Apply) continue;
                    array[match.TextColumn] = match.Translation;
                    applied++;
                    var twice = actual.Match(gridName, index, row["rowIndex"]!.GetValue<int>(), array.Select(x => x!.GetValue<string>()).ToArray());
                    if (twice.Kind == MatchKind.AlreadyApplied) already++;
                }
            }
            var originalGrids = before["importGridList"]!.AsArray();
            var modifiedGrids = book["importGridList"]!.AsArray();
            for (int g = 0; g < originalGrids.Count; g++)
            {
                var originalRows = originalGrids[g]!["rows"]!.AsArray(); var modifiedRows = modifiedGrids[g]!["rows"]!.AsArray();
                for (int r = 0; r < originalRows.Count; r++)
                {
                    var a = originalRows[r]!["strings"]!.AsArray(); var b = modifiedRows[r]!["strings"]!.AsArray();
                    for (int c = 0; c < a.Count; c++)
                        if (a[c]?.ToJsonString() != b[c]?.ToJsonString()) { changedCells++; b[c] = a[c] == null ? null : JsonNode.Parse(a[c]!.ToJsonString()); }
                }
            }
            Test("Actual extracted book: exactly 26 Text cells; all remaining content preserved", () =>
                Check(applied == 26 && already == 26 && changedCells == 26 && book.ToJsonString() == before.ToJsonString(), $"actual fixture mismatch: applied={applied} already={already} cells={changedCells}"));
        }
    }
    Console.WriteLine($"PASSED {passed} checks; Unity/game execution NOT_RUN");
}
finally
{
    string temporaryRoot = Path.GetFullPath(testRoot).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
    if (!Path.GetFullPath(root).StartsWith(temporaryRoot, StringComparison.OrdinalIgnoreCase) || !Path.GetFileName(root).StartsWith("monmusu-mod-tests-", StringComparison.Ordinal))
        throw new InvalidOperationException("Unexpected temporary test directory");
    Directory.Delete(root, true);
}

sealed class LocalHandler : HttpMessageHandler
{
    readonly string root;
    readonly string? failPath;
    public LocalHandler(string root, string? failPath = null) => (this.root, this.failPath) = (root, failPath);
    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (request.RequestUri!.AbsolutePath.TrimStart('/') == failPath) throw new HttpRequestException("Simulated network interruption");
        string path = TranslationPackage.ResolvePath(root, request.RequestUri!.AbsolutePath.TrimStart('/'));
        return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent(File.ReadAllBytes(path)) });
    }
}

sealed class ManagerFixture
{
    public class State { public ManagerFixture __4__this => new(); }
    public class _Preload_d__901 : State { public bool MoveNext() => false; }
    public class _Preload_d__902 : State { public void MoveNext() { } }
    public class _Invalid_d__1 { public object __4__this => new(); public bool MoveNext() => true; }
    public class _Ambiguous_d__2 : State { public bool MoveNext() => false; }
    public class _Ambiguous_d__3 : State { public bool MoveNext() => false; }
}

sealed class JsonMasterNode : IMasterNode
{
    readonly JsonNode node;
    readonly Action<JsonNode>? replace;
    public JsonMasterNode(JsonNode node, Action<JsonNode>? replace = null) => (this.node, this.replace) = (node, replace);
    public IMasterNode? Field(string name) => node is JsonObject obj && obj[name] is { } child ? new JsonMasterNode(child, next => obj[name] = next) : null;
    public IEnumerable<IMasterNode>? Elements() => node is JsonArray array ? array.Select((child, index) =>
        (IMasterNode)new JsonMasterNode(child!, next => array[index] = next)).ToArray() : null;
    public string? Text
    {
        get => node is JsonValue value && value.TryGetValue<string>(out var text) ? text : null;
        set => replace!(JsonValue.Create(value)!);
    }
}
