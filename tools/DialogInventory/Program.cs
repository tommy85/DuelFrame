// Read public type declarations without loading or running the supplied assembly.
using System.Reflection;
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;
using System.Text.Json;

if (args.Length != 1) throw new ArgumentException("Expected a local Assembly-CSharp.dll path");
using var input = File.OpenRead(args[0]);
using var image = new PEReader(input);
var metadata = image.GetMetadataReader();
string Name(StringHandle name) => metadata.GetString(name);
TypeDefinition TypeNamed(string name) => metadata.TypeDefinitions.Select(h => metadata.GetTypeDefinition(h))
    .Single(t => Name(t.Name) == name && Name(t.Namespace) is "Il2CppYgomGame.Duel" or "YgomGame.Duel");

var engine = TypeNamed("Engine");
var type = engine.GetNestedTypes().Select(h => metadata.GetTypeDefinition(h))
    .Single(t => Name(t.Name) == "DialogType");
var types = new SortedDictionary<string,int>();
foreach (var field in type.GetFields().Select(h => metadata.GetFieldDefinition(h)))
{
    if (!field.Attributes.HasFlag(FieldAttributes.Literal) || !field.Attributes.HasFlag(FieldAttributes.Public)) continue;
    var initial = metadata.GetConstant(field.GetDefaultValue());
    if (initial.TypeCode != ConstantTypeCode.Int32) throw new InvalidDataException("Unexpected DialogType base");
    types.Add(Name(field.Name), metadata.GetBlobReader(initial.Value).ReadInt32());
}

IEnumerable<PropertyDefinition> Properties(TypeDefinition owner)
{
    foreach (var h in owner.GetProperties())
    {
        var p = metadata.GetPropertyDefinition(h);
        var getter = p.GetAccessors().Getter;
        if (!getter.IsNil && (metadata.GetMethodDefinition(getter).Attributes & MethodAttributes.MemberAccessMask)
            == MethodAttributes.Public) yield return p;
    }
}

bool Shows(TypeDefinition panel)
{
    var visited = new HashSet<EntityHandle>();
    while (true)
    {
        foreach (var p in Properties(panel))
        {
            if (Name(p.Name) != "isShowing") continue;
            var signature = metadata.GetBlobReader(p.Signature);
            signature.ReadSignatureHeader();
            return signature.ReadCompressedInteger() == 0 && signature.ReadSignatureTypeCode() == SignatureTypeCode.Boolean;
        }
        var parent = panel.BaseType;
        if (parent.IsNil || parent.Kind != HandleKind.TypeDefinition || !visited.Add(parent)) return false;
        panel = metadata.GetTypeDefinition((TypeDefinitionHandle)parent);
    }
}

var panels = new SortedDictionary<string,string>();
var unverified = new List<string>();
foreach (var p in Properties(TypeNamed("RunEffectWorker")))
{
    string key = Name(p.Name);
    if (key.StartsWith('_') || key.StartsWith("Native", StringComparison.Ordinal)) continue;
    var signature = metadata.GetBlobReader(p.Signature);
    signature.ReadSignatureHeader();
    if (signature.ReadCompressedInteger() != 0 || signature.ReadSignatureTypeCode() != SignatureTypeCode.TypeHandle) continue;
    var handle = signature.ReadTypeHandle();
    if (handle.Kind == HandleKind.TypeReference)
    {
        // A forwarded controller cannot be verified within this file.
        var reference = metadata.GetTypeReference((TypeReferenceHandle)handle);
        string external = Name(reference.Name);
        if (external.EndsWith("Dialog", StringComparison.Ordinal))
        {
            panels.Add(key, external);
            unverified.Add(key);
        }
        continue;
    }
    if (handle.Kind != HandleKind.TypeDefinition) continue;
    var panel = metadata.GetTypeDefinition((TypeDefinitionHandle)handle);
    string name = Name(panel.Name);
    if (!name.EndsWith("Dialog", StringComparison.Ordinal)) continue;
    panels.Add(key, name);
    if (!Shows(panel)) unverified.Add(key);
}
Console.WriteLine(JsonSerializer.Serialize(new { types, panels, unverified }));
