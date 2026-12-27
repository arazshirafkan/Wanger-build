# Interoperability

Wanger Build coordinates work around models and schedules made elsewhere. It does not author them and it cannot display a
model.

| Format | In | Out | Checked with |
|---|---|---|---|
| Microsoft Project XML | Yes | Yes | Read back by MPXJ, an independent library |
| Primavera P6 XER | Yes | No | Files written in the tests; no export from a real P6 installation was available |
| CSV, Excel | Schedules and bills of quantities | Every register | Tests |
| PDF | Stored, text searchable | Every register | Tests |
| BCF 2.0, 2.1, 3.0 | Yes | 2.1 | Our 2.1 files read by an independent BCF client |
| IFC | Stored as document revisions; header summary only | The stored file | Tests |
| DWG, DXF, IFCZIP | Stored and versioned | The stored file | |
| REST and signed webhooks | [API_DESIGN.md](API_DESIGN.md) | | Tests |

Binary `.mpp` files are not read: save them as XML in Microsoft Project.

## Schedule files

The file is read and previewed before anything is stored. The preview lists every point in which the plan here will differ
from the file. What has no equivalent is named, never dropped silently:

- level-of-effort and WBS-summary activities, inactive tasks and tasks of other projects are left out;
- fractions of a day are rounded up, because durations here are whole working days;
- date constraints become an earliest start or a deadline, or are left out;
- the file's calendars are not taken over: the organization's working days and holidays apply, so dates can differ;
- progress in the file arrives as it is, although nobody approved it here.

An import holds up to 50,000 activities. A larger file is refused, not shortened. P6 files do not state their character
set; UTF-8 is tried first, then Windows-1252.

## Model issues (BCF)

A topic keeps its GUID in every program, so importing a file twice creates nothing twice. Changes made here are never
overwritten by a file; the differences are reported. Element GlobalIds, the camera and the image are kept and written
again on export.

## IFC

The schema version, authoring application, storeys and element counts are read by scanning the file, not by a full IFC
parser. **They must not be used as quantities.**

### Viewer: design, not built

There is no viewer, and the interface does not suggest one. The intended design, for whoever builds it:

1. *Conversion on the server.* The worker converts an approved IFC revision into compact geometry fragments and a table of
   `GlobalId`, type, name and storey. Models of hundreds of megabytes are too slow to parse on a phone, and conversion
   once per revision is cheaper than once per visit. Candidates: `web-ifc` (MPL-2.0) and IfcOpenShell (LGPL-3.0).
   Conversion runs hostile input through a native parser, so it needs its own container without network, with limits on
   memory and time.
2. *Storage.* Fragments are stored beside the revision and served through the same authorized download.
3. *Display.* A lazily loaded page with three.js (MIT). Without WebGL it shows the element table.
4. *Links.* A new `model_elements` table keyed by document and `GlobalId`; RFIs, defects, activities and BCF issues point
   to it. Links survive a new revision when the `GlobalId` does, and are reported when it does not.

It was left out because an unfinished viewer would be worse than none: the geometry of real models, memory on phones and
the safety of the parser need testing with real files, and none were available.
