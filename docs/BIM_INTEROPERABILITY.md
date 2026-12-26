# BIM interoperability

Wanger Build coordinates work around models; it does not author or display them.

| Format | Today |
|---|---|
| IFC | Stored as document revisions. The schema version, authoring application, storeys and element counts are read |
| PDF | Stored; text is searchable |
| DWG, DXF, IFCZIP, BCFZIP | Stored and versioned only |
| CSV, Excel | Import of bills of quantities and schedules; export of every register |
| BCF, XER, MS Project | Not supported yet |

A model revision has an approval state, so people can see which version is current and what replaced it. RFIs, defects
and activities can be linked to it.

**Planned.** A browser viewer using a permissively licensed IFC library, with element identifiers (`GlobalId`) that
records can point to; then BCF import and export for issues. Element counts today are read by scanning the file, not by
a full IFC parser, and must not be used as quantities.
