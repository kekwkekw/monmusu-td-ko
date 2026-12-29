using System.Text.RegularExpressions;

namespace MonmusuMod.Core;

public static class UiDisplayText
{
    public const string GameTitleJp = "モンスター娘TDX";
    public const string GameTitleKo = "몬스터 소녀 TD X";

    public static bool ContainsHangul(string? value) => value != null && value.Any(ch =>
        ch is >= '\uAC00' and <= '\uD7A3' or >= '\u1100' and <= '\u11FF' or >= '\u3130' and <= '\u318F');

    // These are executable DateTime formats, not prose. Restrict recognition to
    // an entire numeric date/time pattern with at least one separator.
    public static bool IsDateFormat(string value) => Regex.IsMatch(value,
        @"^(?:yyyy|yy|MM|M|dd|d|HH|H|hh|h|mm|m|ss|s)(?:[/ :.-](?:yyyy|yy|MM|M|dd|d|HH|H|hh|h|mm|m|ss|s))+$");

    // The same source labels a heading elsewhere, but this button returns to the title.
    public static string ContextLabel(string source, string translated, string? path) =>
        source == "タイトル" && translated == "제목" &&
        path?.EndsWith("Canvas-AdvUI/Config/Buttons/Button-BackTitle/Label", StringComparison.Ordinal) == true
            ? "타이틀로" : translated;

    // A popup may be reparented after its labels are populated. Verify the
    // displayed form from the original, including path-specific abbreviations.
    public static bool MatchesLabel(string source, string displayed, string path, Func<string, string?> translate)
    {
        if (source == displayed) return false;
        string? direct = translate(source);
        string text = direct == null ? source : ContextLabel(source, direct, path);
        return Render(text, path, translate) == displayed;
    }

    public static string Render(string value, string path, Func<string, string?> translate)
    {
        // Deck tabs receive the already formatted default name. Never write it back to the deck or edit field.
        if (value.Length == 4 && value.StartsWith("チーム", StringComparison.Ordinal) && value[3] is >= '1' and <= '5' &&
            (path.EndsWith("/DeckObject/Tab/TeamName(Clone)/On/Text", StringComparison.Ordinal) ||
             path.EndsWith("/DeckObject/Tab/TeamName(Clone)/Off/Text", StringComparison.Ordinal)) &&
            translate("チーム{0}") is { } team)
            return team.Replace("{0}", value[3..], StringComparison.Ordinal);
        value = CompactWeapon(value, path);
        if (value.Length > 0 && value[0] is 'ゲ' or 'ダ')
            return Download(value, path, translate);
        if (value.Length > 0 && value[0] is 'あ' or '出' or '所' or 'ス' or '最' or >= '0' and <= '9')
            value = RenderCount(value, path, translate);
        if (path.EndsWith("/SeasonPassButton/RemainDate/Remain", StringComparison.Ordinal))
        {
            var match = Regex.Match(value, @"^(\d{1,2})日まで$");
            if (match.Success && translate("{0}日まで") is { } template)
                return template.Replace("{0}", match.Groups[1].Value, StringComparison.Ordinal);
        }
        if (path.Contains("/BattleLogBanner(Clone)/", StringComparison.Ordinal) && path.EndsWith("/TopArea/Date", StringComparison.Ordinal))
        {
            var match = Regex.Match(value, @"^(\d{4})年(\d{1,2})月(\d{1,2})日$");
            if (match.Success) return $"{match.Groups[1].Value}-{match.Groups[2].Value.PadLeft(2, '0')}-{match.Groups[3].Value.PadLeft(2, '0')}";
        }
        if ((path.Contains("/Section(Clone)/", StringComparison.Ordinal) || path.Contains("/SectionLong(Clone)/", StringComparison.Ordinal))
            && path.EndsWith("/ProgressText", StringComparison.Ordinal))
            return value == "진행도\n" ? "진행\n" : value == "진행도" ? "진행" : value;
        if (path.EndsWith("/RecomDaughterLV/Title", StringComparison.Ordinal))
        {
            string plain = Regex.Replace(value, @"</?cspace(?:=[^>]+)?>", "");
            if (plain == "권장 몬스터 소녀Lv:") return "권장 Lv:";
        }
        if (path.Contains("/Ranch_View(Clone)/", StringComparison.Ordinal) && path.EndsWith("/ExpTextRoot/TitleText", StringComparison.Ordinal)
            && value == "몬스터 소녀 EXP  :") return "유닛 EXP :";
        return value;
    }

    // Title_FirstDownload.m_mainText and the startup canvas receive rendered
    // strings. Look up the approved UI format and copy the game's arguments.
    const string FirstDownload = "ゲームに必要なデータをダウンロードします。\r\n\r\nダウンロードサイズ: {0}\n\r\n" +
        "※ボイスなど一部のデータは必要に応じて都度ダウンロードされます。\r\n" +
        "※ご利用の環境によってはダウンロードに時間がかかる場合があります。\r\nWi-Fi環境での実行をおすすめいたします。";
    static readonly Regex DownloadSize = new(@"\A[0-9]+(?:[.,][0-9]+)*[ \t\u00a0]*(?:B|KB|MB|GB|TB)\z");
    static readonly Regex DownloadCount = new(@"\Aダウンロード中\(([0-9]+)/([0-9]+)\)\z");

    static string Download(string value, string path, Func<string, string?> translate)
    {
        bool At(string suffix) => path == suffix || path.EndsWith("/" + suffix, StringComparison.Ordinal);
        // The live canvas manager reparents the serialized DownLoad bar on startup.
        if (value[0] == 'ダ' && (At("ExtraCanvas/DownLoad/Text") ||
            At("ExtraCanvas/CanvasManagerContent/DownLoad/Text") ||
            At("GameStartLoadingScreen/Message/MessageText") || At("GameStartLoadingScreen(Clone)/Message/MessageText")))
        {
            var match = DownloadCount.Match(value);
            if (match.Success && translate("ダウンロード中({0}/{1})") is { } counted)
                return counted.Replace("{0}", match.Groups[1].Value).Replace("{1}", match.Groups[2].Value);
        }
        if (value[0] != 'ゲ' || !(At("Title_FirstDownload/WindowBase/Text") || At("Title_FirstDownload(Clone)/WindowBase/Text")))
            return value;

        // Unity can normalize line endings. Compare only this template with
        // CRLF folded into LF. Keep the approved paragraph spacing on output.
        var input = value.Replace("\r\n", "\n");
        var format = FirstDownload.Replace("\r\n", "\n");
        int at = format.IndexOf("{0}", StringComparison.Ordinal);
        int length = input.Length - format.Length + 3;
        if (length <= 0 || !input.StartsWith(format[..at], StringComparison.Ordinal) ||
            !input.EndsWith(format[(at + 3)..], StringComparison.Ordinal)) return value;
        string size = input.Substring(at, length);
        return DownloadSize.IsMatch(size) && translate(FirstDownload) is { } body
            ? body.Replace("{0}", size) : value;
    }
    // Prefab text is often replaced with a formatted value before Text/TMP receives
    // it. Match only the known renderer and restore the exact original digits.
    static string RenderCount(string value, string path, Func<string, string?> translate)
    {
        string Numeric(string jp, string regex)
        {
            var match = Regex.Match(value, regex);
            return match.Success && translate(jp) is { } ko
                ? ko.Replace("{0}", match.Groups[1].Value, StringComparison.Ordinal) : value;
        }
        if (path.EndsWith("/HomeSugorokuEventButton/Period", StringComparison.Ordinal))
        {
            var time = Regex.Match(value, @"\Aあと ([0-9]{2,}):([0-9]{2})\z");
            if (time.Success && translate("あと {0:00}:{1:00}") is { } ko)
                return ko.Replace("{0:00}", time.Groups[1].Value).Replace("{1:00}", time.Groups[2].Value);
            return Numeric("あと {0}日", @"\Aあと ([0-9]+)日\z");
        }
        if (path.Contains("Shop_SaleContent", StringComparison.Ordinal) && path.EndsWith("/Remain/Text", StringComparison.Ordinal))
            return Numeric("あと{0}日", @"\Aあと *([0-9]+)日\z");
        if (path.EndsWith("/TitleState/DelegateCount/Text", StringComparison.Ordinal))
            return Numeric("{0}回", @"\A([0-9]+)回\z");
        if (path.Contains("Quest_", StringComparison.Ordinal) && path.Contains("/Section", StringComparison.Ordinal)
            && (path.EndsWith("/Off/Text", StringComparison.Ordinal) || path.EndsWith("/On/Text", StringComparison.Ordinal)))
            return Numeric("{0}章", @"\A([0-9]+)章\z");
        if (path.EndsWith("/Image/FirstText", StringComparison.Ordinal))
        {
            if (path.Contains("/SelfTotalKillScore/", StringComparison.Ordinal))
                return Numeric("あと{0}体で", @"\Aあと([0-9,]+)体で\z");
            if (path.Contains("/HuntEventViewNode/", StringComparison.Ordinal) || path.Contains("/OnceMaxKillScore/", StringComparison.Ordinal))
                return Numeric("{0}体到達で", @"\A([0-9,]+)体到達で\z");
        }
        if (path.EndsWith("/NameGroup/EnemyCountText", StringComparison.Ordinal))
            return Numeric("出現敵数：{0}", @"\A出現敵数：([0-9]+)\z");
        if (path.EndsWith("/PossText/NumText", StringComparison.Ordinal))
            return Numeric("所持数：{0}", @"\A所持数：([0-9,]+)\z");
        if (path.EndsWith("/Item/Text_ItemExplanation", StringComparison.Ordinal))
            return Numeric("スタミナを{0}回復します。", @"\Aスタミナを([0-9]+)回復します。\z");
        if (path.EndsWith("/PassWord/Text_2", StringComparison.Ordinal) || path.EndsWith("/WindowBase/LimitText", StringComparison.Ordinal))
            return Numeric("最大文字数は{0}文字までです。", @"\A最大文字数は([0-9]+)文字までです。\z");
        return value;
    }
    // Live news is separate from the offline Master. Bind only complete, known
    // headings. Neither the dates nor the changing announcement body are keys.
    static readonly (string Jp, string Ko)[] NewsTitles =
    {
        ("「週末限定ガチャ」開催！", "‘주말 한정 뽑기’ 개최!"),
        ("プレミアムダンジョンの復刻と週末パックを販売開始！", "프리미엄 던전 복각 및 주말 팩 판매 시작!"),
        ("「スタートダッシュガチャ」「おまけ付きスタートダッシュ特別ガチャ」の購入回数のリセットおよび再度購入について",
         "‘스타트 대시 뽑기’와 ‘보너스 포함 스타트 대시 특별 뽑기’ 구매 횟수 초기화 및 재구매 안내"),
        ("ガチャ更新のお知らせ", "뽑기 갱신 안내")
    };

    // The quest dialog combines a translated format, a wallet name and a
    // literal stamina argument. Bind the complete, reviewed fixed message
    // in both directions. A different cost (e.g. a key) must pass through.
    static (string Jp, string Ko)? SkipConfirmation(string value, Func<string, string?> toKorean)
    {
        const string format = "<color=#FF454A>{0}</color>と<color=#FF454A>{1}</color>を消費して\r\nクエストをスキップします。";
        const string ticket = "スキップチケット", stamina = "スタミナ";
        string Lines(string s) => value.Contains("\r\n", StringComparison.Ordinal) ? s : s.Replace("\r\n", "\n");
        static string Expand(string s, string a, string b) => s.Replace("{0}", a).Replace("{1}", b);
        var original = Expand(format, ticket, stamina);
        if (toKorean(original) is not { } localized) return null;
        var pair = (Jp: Lines(original), Ko: Lines(localized));
        if (value == pair.Jp || value == pair.Ko) return pair;
        if (toKorean(format) is not { } translated ||
            !translated.Contains("{0}", StringComparison.Ordinal) ||
            !translated.Contains("{1}", StringComparison.Ordinal)) return null;
        var ticketKo = toKorean(ticket) ?? ticket;
        var staminaKo = toKorean(stamina) ?? stamina;
        foreach (var template in new[] { Lines(format), Lines(translated) })
            if (value == Expand(template, ticketKo, stamina) || value == Expand(template, ticketKo, staminaKo) ||
                value == Expand(template, ticket, stamina) || value == Expand(template, ticket, staminaKo))
                return pair;
        return null;
    }

    // The title scene inserts the native product name even when the master
    // template has already been localized. Match the entire expanded dialog.
    static (string Jp, string Ko)? Maintenance(string value, Func<string, string?> toKorean)
    {
        const string format = "ただいまメンテナンスを行っております。\r\nメンテナンス中は「{0}」を\r\nプレイすることができません。\r\n\r\n詳細はお知らせをご確認下さい。";
        if (toKorean(format) is not { } ko || !ko.Contains("{0}", StringComparison.Ordinal)) return null;
        string Lines(string body) => value.Contains("\r\n", StringComparison.Ordinal) ? body : body.Replace("\r\n", "\n");
        var jp = Lines(format.Replace("{0}", GameTitleJp));
        var localized = Lines(ko.Replace("「{0}」을(를)", "「{0}」를").Replace("{0}", GameTitleKo));
        return value == jp || value == localized || value == Lines(ko.Replace("{0}", GameTitleJp))
            ? (jp, localized) : null;
    }

    // Unity formats these master strings before assigning the TMP label.
    // Reconstruct only the observed slot, using the actual reviewed template.
    public static (string Jp, string Ko)? FormattedLabel(string path, string value,
        Func<string, string?> toKorean, Func<string, string?> toJapanese)
    {
        bool Ends(string suffix) => path.EndsWith(suffix, StringComparison.Ordinal);
        if (value.Length > 40 && (value.Contains("「" + GameTitleJp + "」", StringComparison.Ordinal) ||
            value.Contains("「" + GameTitleKo + "」", StringComparison.Ordinal)) &&
            Maintenance(value, toKorean) is { } maintenance) return maintenance;
        if (Ends("/Quest_StandbyDelegation(Clone)/WindowBase/Text_Explanation") ||
            Ends("/Quest_StandbyDelegation/WindowBase/Text_Explanation"))
            return SkipConfirmation(value, toKorean);
        // This modal is reparented during opening. Require the complete
        // reviewed body on either side and preserve only its live clock.
        if (value.Contains("MoP", StringComparison.Ordinal))
        {
            const string pass = "現在開催中の<color=#ffff1e>マンスリーパス</color>が残り{1}で終了します。\r\nミッションからMoPの入手をお忘れないようご注意ください。";
            if (toKorean(pass) is { } passKo && passKo.Contains("{1}", StringComparison.Ordinal))
            {
                var clock = Regex.Match(value, @"[0-9]{1,4}:[0-5][0-9](?::[0-5][0-9])?");
                if (clock.Success)
                {
                    string Expand(string template) => template.Replace("{1}", clock.Value)
                        .Replace("\r\n", value.Contains("\r\n", StringComparison.Ordinal) ? "\r\n" : "\n");
                    var pair = (Jp: Expand(pass), Ko: Expand(passKo));
                    if (value == pair.Jp || value == pair.Ko) return pair;
                }
            }
        }
        if (path.Contains("News_", StringComparison.Ordinal))
            foreach (var title in NewsTitles)
                if (value == title.Jp || value == title.Ko) return title;
        // ExtraPrizeView renders the item name and its separator separately
        // from the balance. Resolve only an unambiguous live Master pair.
        if (Ends("/TextGroup/Text_Title") && (path.Contains("/Home_Gacha/", StringComparison.Ordinal) ||
            Ends("/ExtraPrizeView/TextGroup/Text_Title") || Ends("/ExtraPrizeView(Clone)/TextGroup/Text_Title")))
        {
            var title = value.TrimEnd(' ', '　');
            if (title.Length < 2 || title[^1] is not (':' or '：')) return null;
            var item = title[..^1].TrimEnd(' ', '　');
            if (item.Length == 0) return null;
            var tail = value[item.Length..];
            var original = ContainsHangul(item) ? toJapanese(item) : item;
            if (original != null && toKorean(original) is { } localized &&
                (item == original || item == localized) && toJapanese(localized) == original)
                return (original + tail, localized + tail);
            return null;
        }
        const string profile = "/Story_Detail(Clone)/RightZone/Profile/";
        const string time = " <color=#78F9D3>{0}</color>秒";
        bool numeric = false;
        bool secret = path.Contains("Quest_Secret_", StringComparison.Ordinal) ||
                      path.Contains("QuestSecretContent/", StringComparison.Ordinal);
        string source;
        if (secret)
        {
            if (value.StartsWith("ハイスコア : ") || value.StartsWith("최고 점수: "))
            {
                source = "ハイスコア : {0}";
                numeric = true;
            }
            else if (value.StartsWith("順位 : 上位") || value.StartsWith("순위: 상위 "))
            {
                source = "順位 : 上位{0}％";
                numeric = true;
            }
            else if (value.StartsWith("【")) source = "【{0}】タイプボーナス";
            else if (value.EndsWith("のみ出撃可能") || value.EndsWith("만 출격 가능")) source = "{0}のみ出撃可能";
            else return null;
        }
        else if (Ends(profile + "ProfileNameText")) source = "名前： {0}";
        else if (Ends(profile + "ProfileTypeText")) source = "種族名： {0}";
        else if (Ends("/UniqueWeapon_NameView/OwnerText") || Ends("/UniqueWeapon_NameView(Clone)/OwnerText"))
            source = "{0}専用武器";
        else
        {
            numeric = true;
            if (Ends("/CoolTime/CoolTimeText")) source = "準備時間" + time;
            else if (Ends("/FirstCoolTime/FirstCoolTimeText")) source = "初回のみ" + time;
            else if (Ends("/SubSkillTextArea(Clone)/LockImage/Text") || Ends("/SubSkillTextArea/LockImage/Text"))
                source = "クラスチェンジ{0}回目で開放";
            else return null;
        }
        if (toKorean(source) is not { } translated) return null;
        string? Argument(string template)
        {
            int start = template.IndexOf("{0}", StringComparison.Ordinal);
            if (start < 0 || value.Length <= template.Length - 3 ||
                !value.StartsWith(template[..start], StringComparison.Ordinal) ||
                !value.EndsWith(template[(start + 3)..], StringComparison.Ordinal)) return null;
            return value.Substring(start, value.Length - template.Length + 3);
        }
        var arg = Argument(source) ?? Argument(translated);
        if (arg == null) return null;
        if (secret && !numeric)
        {
            // The link id is a navigation target, not part of the tribe name.
            var match = Regex.Match(arg, @"\A(?:<color=yellow><link=""[^""]+"">(?<name>[^<>]+)</link></color>|(?<name>[^<>]+))\z");
            if (!match.Success) return null;
            var name = match.Groups["name"];
            string? original = ContainsHangul(name.Value) ? toJapanese(name.Value) : name.Value;
            if (original == null || toKorean(original) is not { } localized) return null;
            string Wrap(string s) => arg[..name.Index] + s + arg[(name.Index + name.Length)..];
            return (source.Replace("{0}", Wrap(original)), translated.Replace("{0}", Wrap(localized)));
        }
        if (numeric && !(secret ? Regex.IsMatch(arg, @"\A(?:-|[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)\z") : arg.All(char.IsDigit))) return null;
        string jp = numeric ? arg : toJapanese(arg) ?? arg;
        string ko = numeric ? arg : toKorean(arg) ?? arg;
        return (source.Replace("{0}", jp), translated.Replace("{0}", ko));
    }

    // Used only for cUnitStatusDialog.m_tribeTextPrefix, before the game
    // concatenates the translated ability name. Preserve markup/punctuation.
    public static string TribePrefix(string value, Func<string, string?> translate)
    {
        var match = Regex.Match(value, @"^(?<lead>(?:\s|<[^>]+>)*)種族特性(?=\s|[:：<]|$)");
        if (!match.Success || translate("種族特性") is not { } ko) return value;
        int start = match.Groups["lead"].Length;
        return value[..start] + ko + value[(start + "種族特性".Length)..];
    }

    // Compatibility with the pre-correction CDN. Only this compact label is
    // shortened; other occurrences of the same Korean phrase stay unchanged.
    public static string CompactWeapon(string value, string path) =>
        path.EndsWith("/Unit_StatusView/Class/WeaponTypeNameBase/WeaponTypeNameTitle", StringComparison.Ordinal)
        && value == "무기 종류 :" ? "무기 :" : value;
}
