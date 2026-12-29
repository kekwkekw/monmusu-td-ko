using System.Text.Json.Nodes;
using MonmusuMod.Core;

static class MasterDisplayTests
{
    const string Profile = "Canvas/Story_Detail(Clone)/RightZone/Profile/ScrollView_Home/Viewport/Mask/Content/Text";
    const string Gacha = "Canvas/Gacha_ProvisionRate(Clone)/WindowBase/MessageView/Content2/Text";
    const string Skill = "Canvas/ExSkillTextArea/TextArea/Text";
    const string SkillType = "ntd.database.cSkillDataTable";
    const string Description = "table[].text";

    static MasterUiTranslations Catalog(string table, string type, Dictionary<string, string> entries,
        string field = Description) => new(new(), new() { [table] = new() { [field] = entries } },
        new() { SchemaVersion = 1, Tables = new() { [table] = new() { Class = type } } });

    static JsonObject Table(IEnumerable<string> texts) =>
        new() { ["table"] = new JsonArray(texts.Select(text => new JsonObject { ["text"] = text }).ToArray()) };

    static void Check(bool ok) { if (!ok) throw new Exception("Unexpected Master display result"); }

    public static void Run(Action<string, Action> test)
    {
        test("Both login reward messages keep their Japanese sources until the UI renders them", () =>
        {
            const string ko = "아래 보상을 획득했습니다.";
            var messages = new Dictionary<string,string> { ["下記の報酬を獲得しました。"] = ko, ["下記報酬を獲得しました。"] = ko };
            var catalog = new MasterUiTranslations(new(messages), new() { ["message_data"] = new() { ["table[].message"] = messages } },
                new() { SchemaVersion = 1, Tables = new() { ["message_data"] = new() { Class = "TestMessage" } } });
            var rows = new JsonArray(messages.Keys.Select(s => new JsonObject { ["message"] = s }).ToArray());
            var root = new JsonMasterNode(new JsonObject { ["table"] = rows });
            Check(catalog.ApplyMaster("message_data", "TestMessage", root, displayEnabled: true) == 0);
            Check(rows.Select(x => x!["message"]!.GetValue<string>()).SequenceEqual(messages.Keys));
            foreach (var jp in messages.Keys)
                Check(UiDisplayText.MatchesLabel(jp, ko, "RewardItemsViewPopup(Clone)/WindowBase/Text_Message", catalog.TranslateUi));
            Check(catalog.ApplyMaster("message_data", "TestMessage", root) == 2);
        });
        test("First download matches the approved body only and preserves the complete formatted size", () =>
        {
            const string path = "Canvas/Title_FirstDownload(Clone)/WindowBase/Text";
            const string key = "ゲームに必要なデータをダウンロードします。\r\n\r\nダウンロードサイズ: {0}\n\r\n" +
                "※ボイスなど一部のデータは必要に応じて都度ダウンロードされます。\r\n" +
                "※ご利用の環境によってはダウンロードに時間がかかる場合があります。\r\nWi-Fi環境での実行をおすすめいたします。";
            const string ko = "다운로드\r\n\r\n다운로드 크기: {0}\n\r\n안내";
            string? Lookup(string jp) => jp == key ? ko : null;
            foreach (var amount in new[] { "155.87 MB", "1,024.00  KB", "0 B", "0.07GB" })
            {
                string body = key.Replace("{0}", amount);
                Check(UiDisplayText.Render(body, path, Lookup) == ko.Replace("{0}", amount));
                Check(UiDisplayText.Render(body.Replace("\r\n", "\n"), path, Lookup) == ko.Replace("{0}", amount));
                Check(UiDisplayText.Render(body, "Other/WindowBase/Text", Lookup) == body);
                Check(UiDisplayText.Render(body, path, _ => null) == body);
                Check(UiDisplayText.Render(body + "!", path, Lookup) == body + "!");
            }
            foreach (var amount in new[] { "155.87", "MB", "1.2 GB extra", "0.5 kg", "10 MB\n" })
            {
                var body = key.Replace("{0}", amount);
                Check(UiDisplayText.Render(body, path, Lookup) == body);
            }
        });
        test("Download progress is scoped, preserves actual counts and refuses partial or invented formats", () =>
        {
            const string path = "ExtraCanvas/DownLoad/Text";
            string? Lookup(string jp) => jp == "ダウンロード中({0}/{1})" ? "다운로드 중({0}/{1})" : null;
            foreach (var counts in new[] { "0/0", "05/12", "11/12", "12/12", "459/461", "274/307", "2/26", "8/26", "18/26" })
            {
                var input = "ダウンロード中(" + counts + ")";
                var expected = "다운로드 중(" + counts + ")";
                Check(UiDisplayText.Render(input, path, Lookup) == expected);
                Check(UiDisplayText.Render(input, "ExtraCanvas/CanvasManagerContent/DownLoad/Text", Lookup) == expected);
                Check(UiDisplayText.Render(input, "Other/CanvasManagerContent/DownLoad/Text", Lookup) == input);
                Check(UiDisplayText.Render(input, "ExtraCanvas/GameStartLoadingScreen/Message/MessageText", Lookup) == expected);
                Check(UiDisplayText.Render(input, "Other/DownLoad/Text", Lookup) == input);
                Check(UiDisplayText.Render(input, path, _ => null) == input);
            }
            foreach (var value in new[] { "ダウンロード中(1/2)\n", "ダウンロード中(/2)", "ダウンロード中(1/2)完了", "ダウンロード中(1.5/2)" })
                Check(UiDisplayText.Render(value, path, Lookup) == value);
        });
        test("Beast description matches either language in the list, detail and preview without reusing prior numbers", () =>
        {
            const string type = "ntd.database.cAbilityDataTable", table = "ability_data";
            const string jp = "編成中、ウォリアーとガーディアンの攻撃力と物理防御力が[0,0,0]％上昇";
            const string ko = "편성 중 워리어와 가디언의 공격력과 물리 방어력이 [0,0,0]％ 증가";
            var c = Catalog(table, type, new() { [jp] = ko });
            var data = Table(new[] { jp });
            Check(c.ApplyMaster(table, type, new JsonMasterNode(data), displayEnabled: true) == 1);
            Check(data["table"]![0]!["text"]!.GetValue<string>() == ko);
            foreach (var path in new[] { "Canvas/BomListIcon(Clone)/AbilityText",
                "Canvas/Bom_Detail_StatusView/Skill1Btn/TextArea/Text", "Canvas/Bom_Detail_ProtectionSkill(Clone)/WindowBase/Desc" })
            foreach (var value in new[] { "11", "12", "10", "</font><font=\"FOT-NewRodinProN-EB SDF\" material=\"FOT-NewRodinProN-EB SDF_01\"><color=#78F9D3>12</color></font>" })
            {
                var pair = (jp.Replace("[0,0,0]", value), ko.Replace("[0,0,0]", value));
                Check(c.Display.Resolve(path, pair.Item2, out var slot) == pair && slot == MasterSlot.Ability);
                Check(c.Display.Resolve(path, pair.Item1, out _) == pair);
                Check(c.Display.Resolve(path, pair.Item1 + "!", out _) == null);
            }
            Check(c.Display.Resolve("Canvas/BomListIcon(Clone)/AbilityNameText", jp, out _) == null);
            Check(c.Display.Resolve("Canvas/Bom_Detail_StatusView/Skill2Btn/TextArea/Text", ko, out _) == null);
        });
        test("Tribe branches and unique weapon labels use field-local evidence and reject ambiguous Korean", () =>
        {
            const string type = "ntd.database.cAbilityDataTable";
            const string tribe = "Canvas/StatusDialog/UnitTribeTextArea/TextArea/Viewport/Text";
            const string weapon = "Canvas/UniqueWeapon_StatusView/LayoutGroup/Ability/AbilityText";
            const string effect = "3회 공격할 때마다 3연사 공격";
            const string jp = "3回攻撃を行う毎に3連射攻撃を行う", weaponJp = "3回攻撃を行う毎に3連射攻撃";
            const string conditional = "最大HP+100%[awaked,+20％]、ブロック数+2[awaked,+1]";
            var abilities = new Dictionary<string, string> { [jp] = effect, [conditional] = "최대 HP+100%[awaked,+20％], 저지 수+2[awaked,+1]",
                ["効果"] = "효과", ["効能"] = "효과", ["回復[0,0,0]"] = "회복 [0,0,0]", ["治療[0,0,0]"] = "회복 [0,0,0]" };
            var c = new MasterUiTranslations(new(), new() { ["ability_data"] = new() { [Description] = abilities },
                ["unique_weapon_ability_data"] = new() { [Description] = new() { [weaponJp] = effect } } },
                new() { SchemaVersion = 1, Tables = new() { ["ability_data"] = new() { Class = type },
                    ["unique_weapon_ability_data"] = new() { Class = type } } });
            Check(c.ApplyMaster("ability_data", type, new JsonMasterNode(Table(abilities.Keys)), displayEnabled: true) == abilities.Count);
            Check(c.ApplyMaster("unique_weapon_ability_data", type, new JsonMasterNode(Table(new[] { weaponJp })), displayEnabled: true) == 1);
            Check(c.Display.Resolve(tribe, effect, out _) == (jp, effect));
            Check(c.Display.Resolve(weapon, effect, out var slot) == (weaponJp, effect) && slot == MasterSlot.UniqueWeapon);
            Check(c.Display.Resolve(weapon, jp, out _) == null);
            Check(c.Display.Resolve(tribe, "최대 HP+100%, 저지 수+2", out _)?.Jp == "最大HP+100%、ブロック数+2");
            Check(c.Display.Resolve(tribe, "最大HP+100%+20％、ブロック数+2+1", out _)?.Ko == "최대 HP+100%+20％, 저지 수+2+1");
            Check(c.Display.Resolve(tribe, "최대 HP+100%+20％, 저지 수+2", out _) == null);
            Check(c.Display.Resolve(tribe, "효과", out _) == null && c.Display.Resolve(tribe, "회복 10", out _) == null);
            Check(c.Display.Resolve(tribe, "治療10", out _)?.Ko == "회복 10");
        });
        test("Display bindings use live class, asset, field, text and slot without modifying the native source", () =>
        {
            const string type = "ntd.database.cPictureBookDataTable";
            var a = Catalog("picturebook_data", type, new() { ["本文"] = "소개", ["未読"] = "미열람" });
            var data = Table(new[] { "本文" });
            var node = new JsonMasterNode(data);
            Check(a.ApplyMaster("picturebook_data", "Other", node, displayEnabled: true) == 0 && a.Display.Count == 0);
            for (int i = 0; i < 2; ++i)
                Check(a.ApplyMaster("picturebook_data", type, node, displayEnabled: true) == 0 && a.Display.Count == 1);
            Check(data["table"]![0]!["text"]!.GetValue<string>() == "本文");
            Check(a.Display.Translate(Profile, "本文", out var slot) == "소개" && slot == MasterSlot.PictureBook);
            Check(a.Display.Translate(Gacha, "本文", out _) == null && a.Display.Translate(Profile, "未読", out _) == null);
            Check(a.Display.Translate(Profile + "/UserName", "本文", out _) == null);
            var b = Catalog("gacha_detail_data", "ntd.database.cGachaDetailDataTable", new() { ["本文"] = "안내" });
            Check(b.ApplyMaster("gacha_detail_data", "ntd.database.cGachaDetailDataTable", node, displayEnabled: true) == 0);
            Check(b.Display.Translate(Gacha, "本文", out _) == "안내" && b.Display.Translate(Gacha, " 本文", out _) == null);
            const string subType = "ntd.database.cAttachAbilityDataTable";
            var c = Catalog("attach_ability_data", subType, new() { ["本文"] = "효과" });
            Check(c.ApplyMaster("attach_ability_data", subType, node, displayEnabled: true) == 0);
            const string material = "Canvas/SubSkillCombine_Popup(Clone)/WindowBase/MaterialIconContent/MaterialIcon4/GrayoutObj/";
            Check(c.Display.Translate(material + "Name", "本文", out _) == "효과");
            Check(c.Display.Translate(material + "Title", "本文", out _) == null);
            foreach (var area in new[] { "SubSkillTextArea", "SubSkillTextArea(Clone)" })
            {
                string path = "Canvas/SkillDialog/Scroll View/Viewport/Content/" + area;
                Check(c.Display.Translate(path + "/TextArea/Text", "本文", out var kind) == "효과" && kind == MasterSlot.Subskill);
                Check(c.Display.Resolve(path + "/TextArea/Text", "효과", out _)?.Jp == "本文");
                Check(c.Display.Translate(path + "/LockImage/Text", "本文", out _) == null);
                Check(c.Display.Translate(path + "/Title/TitleText", "本文", out _) == null);
            }
        });
        test("Ambiguous popup labels retain distinct Japanese sources only with full UI coverage", () =>
        {
            const string table = "message_data", type = "ntd.database.cMessageDataTable";
            var catalog = new MasterUiTranslations(new() { ["確認"] = "확인", ["O K"] = "확인", ["装備"] = "장비" },
                new() { [table] = new() {
                    ["table[].title"] = new() { ["確認"] = "확인" },
                    ["table[].message"] = new() { ["O K"] = "확인", ["装備"] = "장비", ["装 備"] = "장비" } } },
                new() { SchemaVersion = 1, Tables = new() { [table] = new() { Class = type } } });
            var data = JsonNode.Parse("{\"table\":[{\"title\":\"確認\",\"message\":\"O K\"},{\"message\":\"装備\"}]}")!;
            var node = new JsonMasterNode(data);
            Check(catalog.ApplyMaster(table, type, node, displayEnabled: true) == 1);
            Check(data["table"]![0]!["title"]!.GetValue<string>() == "確認" &&
                  data["table"]![0]!["message"]!.GetValue<string>() == "O K");
            Check(data["table"]![1]!["message"]!.GetValue<string>() == "장비");
            Check(catalog.ApplyMaster(table, type, node, displayEnabled: false) == 2);
        });
        test("Missing UI group keeps cache path and stale manifests cannot change lookup keys", () =>
        {
            var data = Table(new[] { "本文" });
            var node = new JsonMasterNode(data);
            var a = Catalog("skill_data", SkillType, new() { ["本文"] = "설명" });
            Check(a.ApplyMaster("skill_data", SkillType, node) == 1 && a.Display.Count == 0);
            Check(data["table"]![0]!["text"]!.GetValue<string>() == "설명");
            var b = Catalog("mission_data", "Game.Mission", new() { ["値"] = "값" }, "table[].target");
            data["table"]![0]!["target"] = "値";
            Check(b.ApplyMaster("mission_data", "Game.Mission", node, displayEnabled: true) == 0);
            Check(data["table"]![0]!["target"]!.GetValue<string>() == "値");
        });
        test("Skill composition keeps computed values, markup and literal numbers in scoped displays", () =>
        {
            const string source = "[duration]秒、攻撃力[MAG,0,0]倍、HP[hp,[MAG,1,0]]回復\r\n30％";
            const string target = "[duration]초, 공격력 [MAG,0,0]배, HP [hp,[MAG,1,0]] 회복\r\n30％";
            var a = Catalog("skill_data", SkillType, new() { [source] = target });
            var table = Table(new[] { source, source });
            Check(a.ApplyMaster("skill_data", SkillType, new JsonMasterNode(table), displayEnabled: true) == 0);
            Check(a.Display.TemplateCount == 1);
            const string jp = "10秒、攻撃力<color=red>2.5</color>倍、HP1,200回復\r\n30％";
            Check(a.Display.Translate(Skill, jp, out _) == "10초, 공격력 <color=red>2.5</color>배, HP 1,200 회복\r\n30％");
            foreach (var path in new[] { "Canvas/Game_PlayerInfoZone/SkillInfoLeft/Text",
                "Canvas/Game_PlayerInfoZone(Clone)/SkillInfoRight/Text", "Canvas/Game_SkillInfo(Clone)/Text" })
            {
                var ko = a.Display.Translate(path, jp, out var slot);
                Check(slot == MasterSlot.ExSkill && ko != null && ko == a.Display.Translate(Skill, jp, out _));
                Check(a.Display.Resolve(path, ko!, out _) == (jp, ko));
            }
            Check(a.Display.Translate("Canvas/Game_PlayerInfoZone/SkillInfoLeft/Name", jp, out _) == null);
            Check(a.Display.Translate(Skill, jp.Replace("30％", "35％"), out _) == null);
            Check(a.Display.Translate(Skill, jp.Replace("10秒", "一瞬"), out _) == null);
            Check(a.Display.Translate(Skill, jp + "X", out _) == null);
            Check(a.Display.Translate(Profile, jp, out _) == null);
        });
        test("Ambiguous rendered skill remains unchanged and unknown template syntax stays on the game path", () =>
        {
            var values = new Dictionary<string, string> {
                ["回復[duration]"] = "회복 [duration]", ["回復[cost]"] = "회복량 [cost]", ["効果[other]"] = "효과 [other]" };
            var a = Catalog("skill_data", SkillType, values);
            var data = Table(values.Keys);
            Check(a.ApplyMaster("skill_data", SkillType, new JsonMasterNode(data), displayEnabled: true) == 1);
            Check(a.Display.TemplateCount == 2 && a.Display.Translate(Skill, "回復10", out _) == null);
            Check(data["table"]![2]!["text"]!.GetValue<string>() == "효과 [other]");
        });
    }
}
