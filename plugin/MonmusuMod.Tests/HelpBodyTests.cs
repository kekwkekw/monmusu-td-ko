using MonmusuMod;

static class HelpBodyTests
{
    static void Check(bool ok) { if (!ok) throw new Exception("Unexpected help body mapping"); }

    public static void Run(Action<string, Action> test)
    {
        test("Help text follows the carousel, not the window's animation parent", () =>
        {
            const string path = "/Common_HelpWindow(Clone)/Common_Carousel/ScrollView/Viewport/Content/Content(Clone)/ScrollView/Viewport/ScrollContent/TextSource(Clone)";
            Check(HelpBody.IsBody("Canvas/Page" + path));
            Check(HelpBody.IsBody("Canvas/UI_Com_PopUp_ScaleIn/Control" + path.Replace("(Clone)", "")));
            Check(!HelpBody.IsBody("Canvas/Page" + path.Replace("HelpWindow", "ItemWindow")));
            Check(!HelpBody.IsBody("Canvas/Page" + path.Replace("TextSource", "ImageSource")));
        });
        test("Help body preserves rich text, blank lines, image boundaries and the game's final CRLF", () =>
        {
            const string image = "{\"local_image\":\"HelpWindow/a.png\"}";
            var body = new HelpBody();
            body.Add("\n<b>物語</b>\n" + image + "\n説明\n", "\r\n<b>이야기</b>\r\n" + image + "\r\n설명\r\n");
            Check(body.Resolve("\r\n<b>이야기</b>\r\n") == ("\r\n<b>物語</b>\r\n", "\r\n<b>이야기</b>\r\n"));
            Check(body.Resolve("説明\r\n\r\n") == ("説明\r\n\r\n", "설명\r\n\r\n"));
            Check(body.Resolve("설명\r\n") is null && body.Resolve(image + "\r\n") is null);
        });
        test("A shared Korean caption only resolves with matching neighbouring text", () =>
        {
            const string image = "\n{\"local_image\":\"HelpWindow/a.png\"}\n";
            var body = new HelpBody();
            body.Add("左" + image + "体力", "왼쪽" + image + "HP");
            body.Add("右" + image + "ＨＰ", "오른쪽" + image + "HP");
            Check(body.Ambiguous("HP\r\n") && body.Resolve("HP\r\n") is null);
            Check(body.ResolvePage(new[] { "왼쪽\r\n", "HP\r\n" }, 1) == ("体力\r\n", "HP\r\n"));
            Check(body.ResolvePage(new[] { "右\r\n", "HP\r\n" }, 1) == ("ＨＰ\r\n", "HP\r\n"));
            Check(body.ResolvePage(new[] { "HP\r\n" }, 0) is null);
            Check(body.ResolvePage(new[] { "다른 페이지\r\n", "HP\r\n" }, 1) is null);
        });
        test("Two identical translations require the matching window when sibling captions coincide", () =>
        {
            const string a = "{\"local_image\":\"HelpWindow/a.png\"}\n体力";
            const string b = "{\"local_image\":\"HelpWindow/b.png\"}\nHP";
            var body = new HelpBody();
            body.Add(a, a.Replace("体力", "체력"));
            body.Add(b, b.Replace("HP", "체력"));
            string[] blocks = { "체력\r\n" };
            Check(body.ResolvePage(blocks, 0) is null);
            Check(body.ResolvePage(blocks, 0, source => source == a) == ("体力\r\n", blocks[0]));
            Check(body.ResolvePage(blocks, 0, source => source == b) == ("HP\r\n", blocks[0]));
            Check(body.ResolvePage(blocks, 0, _ => false) is null);
            Check(HelpBody.MatchesWindow("quest", 0, "quest", 42));
            Check(HelpBody.MatchesWindow(null, 42, "quest", 42));
            Check(!HelpBody.MatchesWindow(null, 0, "quest", 42));
            Check(!HelpBody.MatchesWindow("quest", 43, "quest", 42));
            Check(!HelpBody.MatchesWindow("other", 42, "quest", 42));
        });
    }
}
