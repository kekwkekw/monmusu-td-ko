using System.Text;
using System.Text.RegularExpressions;

namespace MonmusuMod.Core;

public enum MasterSlot { None, GachaDetail, PictureBook, Subskill, ExSkill, Ability, UniqueWeapon }

// A package owns this index. Only strings actually found in its typed native
// tables are registered. No Unity objects, native addresses or player data.
public sealed class MasterDisplay
{
    readonly Dictionary<(MasterSlot Slot, string Jp), string?> exact = new();
    readonly Dictionary<(MasterSlot Slot, string Ko), string?> reverse = new();
    readonly Dictionary<MasterSlot, List<SkillText>> templates = new();
    public int Count => exact.Count;
    public int TemplateCount => templates.Values.Sum(list => list.Count);

    internal static MasterSlot Source(string asset, string type, string field) => (asset, type, field) switch
    {
        ("gacha_detail_data", "ntd.database.cGachaDetailDataTable", "table[].text") => MasterSlot.GachaDetail,
        ("picturebook_data", "ntd.database.cPictureBookDataTable", "table[].text") => MasterSlot.PictureBook,
        ("attach_ability_data", "ntd.database.cAttachAbilityDataTable", "table[].text") => MasterSlot.Subskill,
        ("skill_data", "ntd.database.cSkillDataTable", "table[].text") => MasterSlot.ExSkill,
        ("ability_data", "ntd.database.cAbilityDataTable", "table[].text") => MasterSlot.Ability,
        ("unique_weapon_ability_data", "ntd.database.cAbilityDataTable", "table[].text") => MasterSlot.UniqueWeapon,
        _ => MasterSlot.None
    };

    internal bool Register(MasterSlot slot, string jp, string ko)
    {
        if (exact.TryGetValue((slot, jp), out var known) && known == ko) return true;
        if (slot is MasterSlot.ExSkill or MasterSlot.Ability && jp.Contains('['))
        {
            if (slot == MasterSlot.Ability && Conditional.IsMatch(jp))
            {
                // The game omits the inactive branch before setting the tribe
                // label. Match the complete result, never infer awakening level.
                foreach (bool awake in new[] { false, true })
                {
                    string Expand(string s) => Conditional.Replace(s, m =>
                        (m.Groups[1].Value == "awaked") == awake ? m.Groups[2].Value : "");
                    string source = Expand(jp), target = Expand(ko);
                    if (source.Contains('[')) AddTemplate(slot, source, target);
                    else if (!target.Contains('[') && source.Length > 0 && target.Length > 0)
                        AddExact(slot, source, target);
                }
            }
            else if (!AddTemplate(slot, jp, ko) && slot == MasterSlot.ExSkill)
                return false; // Unknown EX grammar keeps the original native formatter.
        }
        AddExact(slot, jp, ko);
        return true;
    }

    static readonly Regex Conditional = new(@"\[(awaked|notawaked),([^\[\]]*)\]");

    void AddExact(MasterSlot slot, string jp, string ko)
    {
        if (!exact.TryAdd((slot, jp), ko) && exact[(slot, jp)] != ko) exact[(slot, jp)] = null;
        if (!reverse.TryAdd((slot, ko), jp) && reverse[(slot, ko)] != jp) reverse[(slot, ko)] = null;
    }

    bool AddTemplate(MasterSlot slot, string jp, string ko)
    {
        if (SkillText.Create(jp, ko) is not { } template) return false;
        if (!templates.TryGetValue(slot, out var list)) templates[slot] = list = new();
        list.Add(template);
        return true;
    }

    static MasterSlot Target(string path)
    {
        bool Ends(string suffix) => path.EndsWith(suffix, StringComparison.Ordinal);
        if (Ends("/Gacha_ProvisionRate(Clone)/WindowBase/MessageView/Content2/Text"))
            return MasterSlot.GachaDetail;
        if (Ends("/Story_Detail(Clone)/RightZone/Profile/ScrollView_Home/Viewport/Mask/Content/Text")
            || Ends("/Quest_EnemyDetail(Clone)/WindowBase/EnemyDesc"))
            return MasterSlot.PictureBook;
        if (Ends("/Subskill(Clone)/Text") || Ends("/SubSkillCombine_Popup(Clone)/WindowBase/CombineIcon/Name")
            || Ends("/SubSkillTextArea/TextArea/Text") || Ends("/SubSkillTextArea(Clone)/TextArea/Text")
            || (Ends("/GrayoutObj/Name") && path.Contains("/SubSkillCombine_Popup(Clone)/WindowBase/MaterialIconContent/MaterialIcon", StringComparison.Ordinal))
            || (Ends("/SaleContent(Clone)/Text") && path.Contains("/AttachAbilityRarityParent(Clone)/", StringComparison.Ordinal)))
            return MasterSlot.Subskill;
        if (Ends("/Game_PlayerInfoZone/SkillInfoLeft/Text") || Ends("/Game_PlayerInfoZone/SkillInfoRight/Text")
            || Ends("/Game_PlayerInfoZone(Clone)/SkillInfoLeft/Text") || Ends("/Game_PlayerInfoZone(Clone)/SkillInfoRight/Text")
            || Ends("/Game_SkillInfo/Text") || Ends("/Game_SkillInfo(Clone)/Text")
            || Ends("/ExSkillTextArea/TextArea/Text") || Ends("/Unit_Detail_ExSkill(Clone)/WindowBase/Rein/Desc")
            || Ends("/Bom_Detail_StatusView/Skill2Btn/TextArea/Text") || Ends("/Bom_Detail_ExSkill(Clone)/WindowBase/Desc"))
            return MasterSlot.ExSkill;
        if (Ends("/BomListIcon(Clone)/AbilityText") || Ends("/Bom_Detail_StatusView/Skill1Btn/TextArea/Text")
            || Ends("/Bom_Detail_ProtectionSkill(Clone)/WindowBase/Desc")
            || Ends("/StatusDialog/UnitTribeTextArea/TextArea/Viewport/Text"))
            return MasterSlot.Ability;
        if (Ends("/UniqueWeapon_StatusView/LayoutGroup/Ability/AbilityText")
            || Ends("/UniqueWeapon_StatusView(Clone)/LayoutGroup/Ability/AbilityText")
            || Ends("/UniqueWeapon_CreateCompletePopup(Clone)/WindowBase/AbilityText"))
            return MasterSlot.UniqueWeapon;
        return MasterSlot.None;
    }

    public string? Translate(string path, string value, out MasterSlot slot)
        => Resolve(path, value, out slot) is { } pair && pair.Jp == value ? pair.Ko : null;

    public (string Jp, string Ko)? Resolve(string path, string value, out MasterSlot slot)
    {
        slot = Target(path);
        if (slot == MasterSlot.None) return null;
        if (exact.TryGetValue((slot, value), out var ko)) return ko == null ? null : (value, ko);
        bool fromKo = UiDisplayText.ContainsHangul(value);
        string? result = fromKo ? reverse.GetValueOrDefault((slot, value)) : null;
        if (fromKo && result == null && reverse.ContainsKey((slot, value))) return null;
        if (templates.TryGetValue(slot, out var list))
        foreach (var template in list)
        {
            var rendered = template.Render(value, fromKo);
            if (rendered == null) continue;
            if (result != null && rendered != result) return null;
            result = rendered;
        }
        if (result == null) return null;
        return fromKo ? (result, value) : (value, result);
    }

    // Reuse values already calculated by Skill.GetText. A plain number that
    // belongs to the prose (for example a fixed 30%) must match literally.
    sealed class SkillText
    {
        static readonly Regex Token = new(@"\[(?:duration|cost|(?:MAG|0),[0-9]+,[0-9]+|(?:attack|hp|defense|mdefense),\[MAG,[0-9]+,[0-9]+\])\]");
        static readonly Regex Amount = new(@"\G(?:</?(?:font|color|size|b|i)(?:=[^<>]+)?>)*[-+]?\d+(?:[.,]\d+)*(?:</?(?:font|color|size|b|i)(?:=[^<>]+)?>)*");
        readonly string[] jp;
        readonly string[] ko;
        readonly string anchor, koAnchor;

        SkillText(string[] jp, string[] ko)
        {
            this.jp = jp;
            this.ko = ko;
            anchor = jp.MaxBy(s => s.Length)!;
            koAnchor = ko.MaxBy(s => s.Length)!;
        }

        public static SkillText? Create(string source, string target)
        {
            var jp = Token.Split(source);
            var ko = Token.Split(target);
            if (jp.Length < 2 || jp.Concat(ko).Any(s => s.Contains('[') || s.Contains(']')) ||
                !Token.Matches(source).Select(m => m.Value).SequenceEqual(Token.Matches(target).Select(m => m.Value)))
                return null;
            return new SkillText(jp, ko);
        }

        public string? Render(string value, bool fromKo)
        {
            var source = fromKo ? ko : jp;
            var target = fromKo ? jp : ko;
            if (!value.StartsWith(source[0], StringComparison.Ordinal) ||
                !value.Contains(fromKo ? koAnchor : anchor, StringComparison.Ordinal))
                return null;
            int at = source[0].Length;
            var text = new StringBuilder(target[0]);
            for (int i = 1; i < source.Length; i++)
            {
                var number = Amount.Match(value, at);
                if (!number.Success) return null;
                at += number.Length;
                if (!value.AsSpan(at).StartsWith(source[i], StringComparison.Ordinal)) return null;
                at += source[i].Length;
                text.Append(number.Value).Append(target[i]);
            }
            return at == value.Length ? text.ToString() : null;
        }
    }
}
