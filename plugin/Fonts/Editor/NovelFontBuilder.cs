using System;
using System.IO;
using UnityEditor;
using UnityEngine;

public static class NovelFontBuilder
{
    public static void Build()
    {
        const string source = "Assets/Fonts/ResourceHanRoundedKR-Bold.ttf";
        var importer = (TrueTypeFontImporter)AssetImporter.GetAtPath(source);
        importer.includeFontData = true;
        importer.fontTextureCase = FontTextureCase.Dynamic;
        importer.SaveAndReimport();
        var font = AssetDatabase.LoadAssetAtPath<Font>(source);
        if (font == null || !font.dynamic || !font.HasCharacter('\uAC00'))
            throw new InvalidOperationException("RHR Bold is not an embedded dynamic font");

        string output = Path.GetFullPath(Path.Combine(Application.dataPath, "../../bundles"));
        Directory.CreateDirectory(output);
        var build = new AssetBundleBuild {
            assetBundleName = "rhr-bold-novel.bundle",
            assetNames = new[] { source },
            addressableNames = new[] { "rhr-bold-novel" }
        };
        if (BuildPipeline.BuildAssetBundles(output, new[] { build },
                BuildAssetBundleOptions.ChunkBasedCompression | BuildAssetBundleOptions.StrictMode,
                BuildTarget.StandaloneWindows64) == null)
            throw new InvalidOperationException("RHR Bold bundle build failed");
        Debug.Log("MM_NOVEL_FONT_BUILT asset=" + font.name + " family=" + string.Join(",", font.fontNames));
    }
}
