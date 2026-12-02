# Rixa Roadmap

This document owns the durable outcome order, not live task status. [GitHub Issues](https://github.com/AChWorks/rixa/issues), PRs, CI and Releases own current contracts, dependency pins, blockers, review state and delivery evidence.

| Continuing product track | Contract and evidence owner |
| --- | --- |
| Native server lifecycle | [#29](https://github.com/AChWorks/rixa/issues/29): supported installation, recoverable lifecycle operations, ownership-aware removal and distinct Purge scope. |
| Account-authorized remote operations | [#49](https://github.com/AChWorks/rixa/issues/49): real user grants, client identity, site isolation and tested remote interoperability. |
| Code-first Site Themes | [#74](https://github.com/AChWorks/rixa/issues/74): safe static publication, isolated preview, authoring and authorized remote operations dependent on #49. |

Completed milestones and their immutable evidence remain in [closed Issues](https://github.com/AChWorks/rixa/issues?q=is%3Aissue+is%3Aclosed) and merged PRs; do not restart them from historical roadmaps.

## Foundation boundaries used by the roadmap

Rixa consumes public versioned AChrix contracts rather than mirroring AChrix Issue state in this roadmap:

| Need | Durable owner / constraint |
| --- | --- |
| Composition, authorization and lifecycle | [AChrix public contracts](https://github.com/AChWorks/achrix/blob/HEAD/docs/architecture/contracts-and-interfaces.md); product policy and domain behavior remain Rixa-owned. |
| Optional authority-to-site resolution and managed selection planning | [AChrix Multi-Site](https://github.com/AChWorks/achrix/blob/HEAD/multisite/README.md); neither resolution nor a selection plan grants domain authority or executes persisted activation. |
| Identity, Audit, Admin and private Media | Their public AChrix Module contracts; Rixa owns roles/grants, site binding, content relationships and deployment. |
| Installation assessment and re-entry planning | [AChrix Installation](https://github.com/AChWorks/achrix/blob/HEAD/installation/README.md); product probes, supported adapters, locks, durable progress and actual effects stay Rixa-owned. |
| Resource tuning | AChrix typed Module resource controls and [operations contract](https://github.com/AChWorks/achrix/blob/HEAD/docs/operations/operability-performance.md); Rixa still measures aggregate/fairness behavior. |
| Public image preparation and private SVG | [AChrix Media](https://github.com/AChWorks/achrix/blob/HEAD/media/README.md); Rixa owns publication, staging, freshness, withdrawal and retention. |
| Search, Settings, Notifications, Gateway and generic lifecycle/recovery | Demand/evidence driven. Do not create empty shared Modules or activate deferred infrastructure merely because Rixa is a CMS. |

Exact Foundation release identity belongs to machine/runtime dependency state and the active implementation evidence. A compatible release change should not require rewriting this roadmap unless the accepted product outcome or public-contract requirement itself changes.


## Product and interface evolution

CMS work remains a first-class product track alongside operational delivery: improve real content, Media, appearance, publication and authorized selected-site tasks without inventing unrelated features. The product specification owns that durable direction; current Issues own the next bounded accepted slice.

The [installation and management contract](installation-and-management.md) defines shared CLI/TUI/web operation behavior and modern, accessible, understandable product interactions. Design core flows before polishing the surfaces; deliver each supported subset truthfully. Avoid speculative infrastructure, empty Modules and unmeasured optimization claims. Installation, update and uninstall are distinct effects even when they share operation state and diagnostics.
