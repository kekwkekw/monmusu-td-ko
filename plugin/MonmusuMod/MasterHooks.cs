using Il2CppInterop.Runtime;
using Il2CppInterop.Runtime.InteropTypes.Arrays;
using Il2CppSystem.Reflection;
using MonmusuMod.Core;
using UnityEngine;

namespace MonmusuMod;

internal static class MasterHooks
{
    internal static bool DisplayEnabled { get; set; }
    [ThreadStatic] static bool applying;
    static readonly HashSet<string> warned = new(StringComparer.Ordinal);
    // Interop regenerates the numeric state-machine suffix after client updates.
    // Resolve the typed owner once, without embedding the iterator type in our DLL.
    static readonly Dictionary<Type, System.Reflection.PropertyInfo> owners = new();

    internal static Type ResolvePreload(string method)
    {
        var manager = typeof(ntd.database.DataBaseManager);
        var iterator = PreloadResolver.Resolve(manager, method);
        owners[iterator] = iterator.GetProperty("__4__this")!;
        return iterator;
    }

    public static void PreloadReady(object __instance, bool __result)
    {
        if (__result) return;
        try
        {
            if (owners[__instance.GetType()].GetValue(__instance) is ntd.database.DataBaseManager database)
                DatabaseReady(database);
        }
        catch (Exception ex) { Plugin.Instance.Log.LogWarning("MM_MASTER_OWNER_FAILED: " + ex); }
    }
    static void DatabaseReady(ntd.database.DataBaseManager database)
    {
        try
        {
            int visited = 0, selected = 0, changed = 0;
            UiLanguageMaster.Prune();
            void Visit(UnityEngine.Object? asset)
            {
                visited++;
                int fields = ApplyAsset(asset);
                if (fields < 0) return;
                selected++;
                changed += fields;
            }
            if (database.m_cache != null)
                foreach (var entry in database.m_cache) Visit(entry.Value);
            if (database.m_cacheSet != null)
                foreach (var entry in database.m_cacheSet)
                    foreach (var item in entry.Value) Visit(item.Item2);
            var display = Plugin.Instance.Package?.MasterUi.Display;
            Plugin.Instance.Log.LogInfo($"MM_MASTER_SCAN cached_assets={visited} selected={selected} applied_fields={changed} display_keys={display?.Count ?? 0} skill_templates={display?.TemplateCount ?? 0} korean={RuntimeLanguage.Korean}");
        }
        catch (Exception ex) { Plugin.Instance.Log.LogWarning("MM_MASTER_FAILED: " + ex); }
    }
    static int ApplyAsset(UnityEngine.Object? asset)
    {
        if (applying || asset == null || Plugin.Instance.Package == null) return -1;
        try
        {
            applying = true;
            string name = asset.name;
            var translations = Plugin.Instance.Package.MasterUi;
            if (!translations.HasMasterAsset(name) || asset.TryCast<ScriptableObject>() == null) return -1;
            var value = new Il2CppSystem.Object(asset.Pointer);
            string className = value.GetIl2CppType().FullName;
            if (!translations.HasMaster(name, className)) return -1;
            var table = UiLanguageMaster.ForAsset(asset);
            int writesBefore = table.Writes;
            translations.ApplyMaster(name, className, new NativeNode(value, table), field =>
            {
                if (warned.Add(name + ":" + field)) Plugin.Instance.Log.LogWarning($"MM_MASTER_FIELD_MISSING table={name} field={field}");
            }, DisplayEnabled);
            int count = table.Writes - writesBefore;
            if (count > 0) Plugin.Instance.Log.LogDebug($"MM_MASTER_APPLIED table={name} class={className} fields={count}");
            return count;
        }
        catch (Exception ex) { Plugin.Instance.Log.LogWarning("MM_MASTER_FAILED: " + ex); return -1; }
        finally { applying = false; }
    }

    // Reflection runs only over manifest-selected fields on exact typed master
    // assets. Strings are assigned through IL2CPP FieldInfo (GC write barrier).
    sealed class NativeNode : IMasterNode
    {
        readonly Il2CppSystem.Object value;
        readonly UiLanguageMaster.Table table;
        readonly UiLanguageMaster.Slot? slot;
        string? source;
        public NativeNode(Il2CppSystem.Object value, UiLanguageMaster.Table table, UiLanguageMaster.Slot? slot = null)
            => (this.value, this.table, this.slot) = (value, table, slot);
        public IMasterNode? Field(string name)
        {
            var type = value.GetIl2CppType();
            var field = type.GetField(name, BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
            if (field == null) return null;
            var child = field.GetValue(value);
            if (child == null) return null;
            return new NativeNode(child, table, new UiLanguageMaster.Slot(value, field, name, type.IsValueType ? slot : null));
        }
        public IEnumerable<IMasterNode>? Elements()
        {
            var nodes = new List<IMasterNode>();
            if (value.GetIl2CppType().IsArray)
            {
                var array = new Il2CppSystem.Array(value.Pointer);
                for (int index = 0; index < array.Length; index++)
                {
                    var child = array.GetValue(index);
                    if (child != null) nodes.Add(new NativeNode(child, table, new UiLanguageMaster.Slot(array, index)));
                }
                return nodes;
            }
            // List<T> implements the native non-generic interfaces. Preserve
            // boxed value-type writeback through the collection's own setter.
            var list = value.TryCast<Il2CppSystem.Collections.IList>();
            var collection = value.TryCast<Il2CppSystem.Collections.ICollection>();
            if (list == null || collection == null) return null;
            for (int index = 0; index < collection.Count; index++)
            {
                var child = list[index];
                if (child != null) nodes.Add(new NativeNode(child, table, new UiLanguageMaster.Slot(list, index)));
            }
            return nodes;
        }
        public string? Text
        {
            get => source = value.GetIl2CppType().FullName == "System.String" ? value.ToString() : null;
            set
            {
                if (value == null || slot == null || source == null) throw new InvalidOperationException("Master string is not assignable");
                table.Bind(slot, source, value);
            }
        }
    }
}
