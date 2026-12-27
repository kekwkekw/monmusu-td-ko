using System.Reflection;

namespace MonmusuMod.Core;

public static class PreloadResolver
{
    public static Type Resolve(Type manager, string method)
    {
        string prefix = "_" + method + "_d__";
        var matches = manager.GetNestedTypes(BindingFlags.Public | BindingFlags.NonPublic)
            .Where(type => type.Name.StartsWith(prefix, StringComparison.Ordinal)
                && type.Name.Length > prefix.Length
                && type.Name.Skip(prefix.Length).All(c => c is >= '0' and <= '9')
                && type.GetProperty("__4__this") is { GetMethod.IsStatic: false } owner
                && owner.PropertyType == manager && owner.GetIndexParameters().Length == 0
                && type.GetMethod("MoveNext", BindingFlags.Instance | BindingFlags.Public |
                    BindingFlags.NonPublic | BindingFlags.DeclaredOnly, null, Type.EmptyTypes, null)
                    ?.ReturnType == typeof(bool))
            .ToArray();
        if (matches.Length != 1)
            throw new MissingMethodException($"Expected one {manager.FullName}.{method} iterator, found {matches.Length}");
        return matches[0];
    }
}
