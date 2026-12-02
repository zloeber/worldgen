# Context: Plex is down: restore the media library from the NAS backup

- Context id: `context-ddfcfab6af8d`
- World: Home Lab (`world-b1d69fcd7919`)
- World state fingerprint: `aa3d01b395a05a18`
- Compiled at: 2026-01-01T00:00:00Z
- Limits: max_entities=40, max_assertions=80

> Everything below was selected from existing World records. Assertions are claims with the status and interpretation level shown, not verified facts. Do not treat candidate, conflicting, or inferred material as settled.

## World orientation

- Purpose: Model my home lab so an agent can help me troubleshoot and administer it
- Scope: Proxmox host, media and home automation services, NAS storage, DNS, and the home network
- Boundaries:
  - No work or employer systems
  - Credentials are referenced by name, never stored
- Intended uses:
  - Explain what breaks when a host goes down
  - Restore a service from backup
- Source expectations:
  - Inventory exports
  - Runbook notes
- Assumptions:
  - Inventory export is current as of the last review
- Terminology:
  - NAS (aliases: storage box): Network attached storage holding media and backups
  - Proxmox (aliases: pve)
- Open questions:
  - Is the weekly backup schedule still in use?

## Agent constraints

- Never reboot the NAS without asking
- Do not read or print credentials

## Entities

### NAS (`e-nas`) - candidate
- Aliases: storage box
- Selected because: assertion_match:a-nas-storage; explicit_relationship:r-nas-backup; explicit_relationship:r-plex-nas; member_of_construct:proposal-2397439842af; name_match:nas; name_match:storage box

### Plex (`e-plex`) - candidate
- Selected because: assertion_match:a-plex-media; explicit_relationship:r-plex-nas; member_of_construct:proposal-2397439842af; name_match:plex

### Proxmox (`e-proxmox`) - candidate
- Aliases: pve
- Selected because: co_occurrence_relationship:r-backup-proxmox-co; explicit_relationship:r-plex-proxmox; member_of_construct:proposal-2397439842af

### Backup Job (`e-backup`) - candidate
- Selected because: assertion_match:a-backup-storage; explicit_relationship:r-nas-backup; term_match:backup

### Nginx Proxy (`e-nginx`) - candidate
- Selected because: explicit_relationship:r-plex-nginx; member_of_construct:proposal-2397439842af

### Pi-hole (`e-pihole`) - candidate
- Selected because: explicit_relationship:r-plex-dns; member_of_construct:proposal-2397439842af

### UPS (`e-ups`) - candidate
- Selected because: explicit_relationship:r-ups-nas

### Core Switch (`e-switch`) - candidate
- Selected because: explicit_relationship_2hop:r-proxmox-switch; explicit_relationship_2hop:r-ups-switch

### Home Assistant (`e-homeassistant`) - candidate
- Aliases: HA
- Selected because: explicit_relationship_2hop:r-ha-dns; explicit_relationship_2hop:r-ha-proxmox

### TLS Certificate (`e-cert`) - candidate
- Selected because: explicit_relationship_2hop:r-nginx-cert

## Assertions

- `a-nas-storage` **NAS** is primary storage
  - status: candidate; interpretation: source_claim; source: src-inventory; evidence: ev-media
  - selected because: assertion_text_match:storage; subject_selected:e-nas
- `a-plex-media` **Plex** is media server
  - status: accepted; interpretation: accepted; source: src-inventory; evidence: ev-media
  - selected because: assertion_text_match:media; subject_selected:e-plex
- `a-backup-storage` **Backup Job** is primary storage
  - status: candidate; interpretation: source_claim; source: src-runbook; evidence: ev-backup
  - selected because: assertion_text_match:storage; subject_selected:e-backup
- `a-backup-nightly` **Backup Job** is nightly
  - status: conflicting; interpretation: source_claim; confidence: 0.7; source: src-runbook; evidence: ev-backup; conflicts with: a-backup-weekly
  - selected because: subject_selected:e-backup
- `a-backup-weekly` **Backup Job** is weekly
  - status: conflicting; interpretation: source_claim; confidence: 0.4; source: src-inventory; valid until: 2026-06-01T00:00:00Z; evidence: ev-backup-old; conflicts with: a-backup-nightly
  - selected because: conflicts_with:a-backup-nightly; subject_selected:e-backup
- `a-pihole-dns` **Pi-hole** is DNS resolver
  - status: candidate; interpretation: source_claim; source: src-runbook; evidence: ev-dns
  - selected because: subject_selected:e-pihole

## Relationships

- `r-ha-dns` Home Assistant resolves_via Pi-hole (basis: explicit; status: candidate; evidence: ev-dns)
- `r-ha-proxmox` Home Assistant runs_on Proxmox (basis: explicit; status: candidate; evidence: ev-runs)
- `r-nas-backup` NAS backed_up_by Backup Job (basis: explicit; status: candidate; evidence: ev-backup)
- `r-nginx-cert` Nginx Proxy depends_on TLS Certificate (basis: explicit; status: candidate; evidence: ev-proxy)
- `r-plex-dns` Plex resolves_via Pi-hole (basis: explicit; status: candidate; evidence: ev-dns)
- `r-plex-nas` Plex depends_on NAS (basis: explicit; status: candidate; evidence: ev-media)
- `r-plex-nginx` Plex exposed_via Nginx Proxy (basis: explicit; status: candidate; evidence: ev-proxy)
- `r-plex-proxmox` Plex runs_on Proxmox (basis: explicit; status: candidate; evidence: ev-runs)
- `r-proxmox-switch` Proxmox connected_to Core Switch (basis: explicit; status: candidate; evidence: ev-net)
- `r-ups-nas` UPS protects NAS (basis: explicit; status: candidate; evidence: ev-ups)
- `r-ups-switch` UPS protects Core Switch (basis: explicit; status: candidate; evidence: ev-ups)
- `r-backup-proxmox-co` Backup Job co_mentioned Proxmox (basis: co_occurrence; status: candidate; evidence: ev-backup)

## Constructs (interpretations)

- `proposal-2397439842af` **Plex group** (group, accepted): 5 entities (NAS, Nginx Proxy, Pi-hole, Plex, Proxmox) are directly related through explicit relationships.
  - members in context: e-nas, e-nginx, e-pihole, e-plex, e-proxmox
  - selected because: task_match:nas,plex
  - caveat: Derived from one entity's direct explicit relationships; neighbours may belong to other groupings too.

## Conflicts

- conflicting assertions: a-backup-nightly, a-backup-weekly

## Evidence

- `ev-backup` source `src-runbook` ref obs:obs-3 observed 2026-01-01T00:00:00Z: "The Backup Job copies the NAS to the offsite bucket nightly at 02:00"
- `ev-backup-old` source `src-inventory` ref obs:obs-2 observed 2026-01-01T00:00:00Z: "Backup Job last ran weekly"
- `ev-dns` source `src-runbook` ref obs:obs-4 observed 2026-01-01T00:00:00Z: "Pi-hole resolves local DNS for Plex and Home Assistant"
- `ev-media` source `src-inventory` ref obs:obs-2 observed 2026-01-01T00:00:00Z: "Plex stores its media library on the NAS share"
- `ev-net` source `src-inventory` ref obs:obs-6 observed 2026-01-01T00:00:00Z: "Router connects to the Core Switch; Proxmox connects to the Core Switch"
- `ev-proxy` source `src-runbook` ref obs:obs-5 observed 2026-01-01T00:00:00Z: "Nginx Proxy exposes Plex on 443 using the TLS Certificate"
- `ev-runs` source `src-inventory` ref obs:obs-1 observed 2026-01-01T00:00:00Z: "Proxmox runs Plex and Home Assistant as guests"
- `ev-ups` source `src-runbook` ref obs:obs-7 observed 2026-01-01T00:00:00Z: "The UPS protects the NAS and the Core Switch"

## Missing knowledge and limits

- No assertions selected for entity TLS Certificate (e-cert).
- No assertions selected for entity Home Assistant (e-homeassistant).
- No assertions selected for entity Nginx Proxy (e-nginx).
- No assertions selected for entity Proxmox (e-proxmox).
- No assertions selected for entity Core Switch (e-switch).
- No assertions selected for entity UPS (e-ups).

## Epistemic notes

- Assertions are source claims or interpretations; candidate and conflicting assertions are not verified facts.
- Constructs are accepted organizational interpretations, not observed facts.
- Inferred and co-occurrence relationships are weaker than explicit relationships.
- Conflicting assertions are listed side by side; none has been resolved.
