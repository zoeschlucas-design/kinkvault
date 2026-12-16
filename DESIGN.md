---
name: KinkVault — Neon Vault
description: Dark navy glass, electric-blue glow, image-forward grids; built for one-handed iPhone Safari use.
colors:
  vault-black: "#02060F"
  vault-navy: "#050D1C"
  glass-panel: "#07112A"
  electric-blue: "#1E90FF"
  signal-blue: "#3BA0FF"
  ice-blue: "#6CC4FF"
  text-primary: "#F3F7FF"
  text-secondary: "#BFD0EA"
  text-muted: "#8399BB"
  draft-amber: "#F1A817"
  danger-rose: "#FF7B97"
typography:
  display:
    fontFamily: "Plus Jakarta Sans, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: "2rem"
    fontWeight: 800
    lineHeight: 1.05
    letterSpacing: "-0.03em"
  headline:
    fontFamily: "Plus Jakarta Sans, -apple-system, sans-serif"
    fontSize: "1.15rem"
    fontWeight: 800
    lineHeight: 1.2
    letterSpacing: "-0.01em"
  body:
    fontFamily: "Plus Jakarta Sans, -apple-system, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 500
    lineHeight: 1.5
  label:
    fontFamily: "Plus Jakarta Sans, -apple-system, sans-serif"
    fontSize: "0.78rem"
    fontWeight: 650
    lineHeight: 1.2
  input:
    fontFamily: "Plus Jakarta Sans, -apple-system, sans-serif"
    fontSize: "16px"
    fontWeight: 500
rounded:
  sm: "12px"
  md: "16px"
  lg: "22px"
  pill: "999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "24px"
  tap: "44px"
components:
  pill:
    backgroundColor: "{colors.glass-panel}"
    textColor: "{colors.text-secondary}"
    rounded: "{rounded.pill}"
    height: "36px"
    padding: "0 13px"
  pill-active:
    backgroundColor: "{colors.electric-blue}"
    textColor: "{colors.text-primary}"
    rounded: "{rounded.pill}"
  button-primary:
    backgroundColor: "{colors.electric-blue}"
    textColor: "{colors.text-primary}"
    rounded: "{rounded.pill}"
    height: "40px"
  card:
    backgroundColor: "{colors.glass-panel}"
    rounded: "{rounded.lg}"
  media-tile:
    backgroundColor: "{colors.glass-panel}"
    rounded: "{rounded.sm}"
  k-button:
    backgroundColor: "{colors.vault-navy}"
    textColor: "{colors.signal-blue}"
    size: "58px"
    rounded: "{rounded.pill}"
---

# KinkVault design system — "Neon Vault"

Source of truth in code: `frontend/src/components/neon-vault.css` (tokens and component styles, loaded last from `Layout.jsx`) and `frontend/src/components/kv-ui.jsx` (GlassCard, Pill, PillRow, PageHeader, StatTile). Lucas's mockups in the redesign brief set the aesthetic; this file records it.

## 1. Brand & Visual Direction

- **North star: the Neon Vault.** A locked archive lit from inside: near-black navy, frosted dark-glass panels, thin electric-blue rims and a soft blue glow. The photographs are the colour; the chrome stays navy and blue.
- **Mode: Operate.** It is an app used one-handed on iPhone Safari at night. Scanability, dense image grids and known patterns (pill tabs, bottom nav, icon tiles) beat spectacle.
- **Brand mark:** a bold blue **K** (solid #3BA0FF with a blue glow, no gradient text) followed by the white "inkVault" wordmark.
- **Signature element:** the 7-slot bottom nav with the raised, glowing circular **K** exactly centred (Home, Explore, Archive | K → AI Search | Uploads, Messages, More).
- **Image-forward:** heroes use a real, darkened upload as the backdrop; categories, collections and studios are photo cards; media grids are dense squares.
- **Real data only:** every number on screen comes from the API. Elements without a backend (premium, follower requests, durations, HD/4K, storage size) are left out rather than faked.

## 2. Color Palette & Tokens (CSS variables)

| Role | Variable | Value |
|---|---|---|
| Page ground | `--nv-bg` | #02060F |
| Ground, upper gradient | `--nv-bg-2` | #050D1C |
| Glass panel (cards, pills) | `--nv-card` | 160° blue tint over rgba(6,14,30,.94) |
| Solid tile ground | `--nv-card-solid` | #07112A |
| Rim (default border) | `--nv-border` | rgba(59,160,255,.30) |
| Rim (active/hover) | `--nv-border-hi` | rgba(92,190,255,.75) |
| Accent | `--nv-accent` | #1E90FF |
| Accent, links/icons | `--nv-accent-2` | #3BA0FF |
| Accent, highlights | `--nv-accent-hi` | #6CC4FF |
| Active fill | `--nv-accent-grad` | 140° #3BA0FF → #1E90FF → #0B5FD6 |
| Glow | `--nv-glow` / `--nv-glow-strong` | 0 0 22px -6px rgba(30,144,255,.45) / 0 0 26px -4px rgba(30,144,255,.75) |
| Text | `--nv-text` / `--nv-text-2` / `--nv-muted` | #F3F7FF / #BFD0EA / #8399BB |

- The older `--kv-*` tokens are remapped onto these (`--kv-primary: var(--nv-accent)`, `--kv-link: var(--nv-accent-2)`, `--kv-rim: var(--nv-border)`, and so on), so legacy pages inherit the palette.
- Status colours: draft amber #F1A817, danger rose #FF7B97. No violet or lavender anywhere.
- Contrast: body text (#F3F7FF, #BFD0EA) is at least 7:1 on the ground; muted #8399BB is at least 4.5:1 and only for secondary labels.

## 3. Typography Scale & Font Rules

- **One family:** Plus Jakarta Sans (self-hosted, preloaded), with the system sans as fallback. Monospace only for codes and data, never as a costume.
- **Scale (phone):** page title 2rem/800/-0.03em · section head 1.02–1.15rem/800 · card title 15px/800 · body 14px/500 · label 12–13px/650 · meta 10.5–12px/600. Desktop page titles grow to 3rem by clamp().
- Inputs are always **16px** so iOS Safari never zooms on focus.
- Counts use `font-variant-numeric: tabular-nums` and `toLocaleString()` (25,753, not 25753).
- Headings are bold white sans, never uppercase-tracked display serif. Tracking floor −0.04em.

## 4. Spacing, Layout Grid & Component Guardrails

**Spacing and grid**
- 4px base: 4 · 8 · 12 · 16 · 24. Page gutters 14–16px on phones. Sections are separated by 22px; a heading sits 10px above its content.
- Media grids: 3 columns under 480px, 4 to 479–1023px, 6 from 1024px, with 6–8px gaps and square tiles. Studio cards: 2 columns on phones.
- The fixed bottom nav is 66px plus the raised K; `main` keeps 92px + `env(safe-area-inset-bottom)` of bottom padding so nothing hides under it. Header and floating prompts respect the safe-area insets.
- No horizontal page scroll at 320px or 390px. Rows that scroll sideways (pill rows, categories, collections) carry a 28px right-edge fade.

**Components (kv-ui.jsx and neon-vault.css)**
- **GlassCard** (`.nv-card`): glass ground, 1px rim, 22px radius, soft glow. Never nest cards.
- **Pill / PillRow** (`.nv-pill`): 36px visual with a 44px hit area; the active pill is filled with the accent gradient and glows. Tabs, filters and month chips all use this one pill.
- **PageHeader**: breadcrumb (functional navigation, not an eyebrow), bold title, tabular subtitle. On Explore, Archive and Studios it sits in a hero card over a real, darkened upload.
- **Quick tiles** (`.nv-quick-tiles`): five square icon tiles in one row; the active one glows.
- **StatTile**: icon, value, label; three real stats (Uploads, Followers, Following) in one glass strip.
- **Media tile**: square, 12px radius, rim + glow, a type badge (video/set) bottom-left and the save button top-right; captions hidden in dense grids.
- **Bottom nav**: 7 equal slots, K raised 12px in a 58px glowing circle; the active item glows ice-blue.
- **Touch:** every control is at least 44×44px (by size or an invisible hit area).
- **iOS cost:** `backdrop-filter` only on the header, bottom nav and sheets; never on cards or per-tile overlays.

**Mockup-exact phone layouts (under 640px)**
- Explore, Profile (menu and media views), Archive, Messages and Studios are built to the pixel measurements in `kv-redesign-tools/specs/*.json`, taken from Lucas's mockups scaled to 390px wide (classes `mx-*` in neon-vault.css; the page root gets `data-mock`).
- On these pages the announcement ticker is hidden and the header (logo ×1.32, search, bell, 32px avatar) floats transparently over a full-bleed hero image that fades into the background. No hero card border.
- Measured anchors (viewport y): Explore hero 0–154, tiles 159 (56 tall), categories 253 (66×82, five across), collections 375 (117×98), New Uploads grid 508 (4 columns, 84×91). Profile avatar 148 (80px), stats 290, About 358, menu rows 428 with a 32px pitch. Archive toolbar 162, chips 204, growth card 248 (136 tall), grid 438 (3 columns, 116×120). Messages tabs 112, search 160, cards 213 (58 tall, 66 pitch). Studios search 173, sort 220, cards 266 (172×158).
- Mockup control sizes (28–32px) are kept visually; on touch screens each one gets an invisible hit area of at least 44px via `::after`.
- Overlay check: `kv-redesign-tools/run-ov.sh <dir>` rebuilds, shoots at the mockup's 390×807 screen, and writes 50% overlays to `kv-redesign-shots/overlay/`.

**Guardrails against generic AI templates**
- No same-size icon-heading-text card grids as page structure; use photo cards, dense grids and lists that show the content.
- No hero-metric template (big number, small label, accent) and no fake stats.
- No kicker/eyebrow labels above headings (the breadcrumb is real navigation).
- No gradient text, no decorative blur, no side-stripe borders on cards, no hard offset shadows, no emoji as icons (lucide-react line icons only, one stroke weight).
- No stock "AI" copy; labels use the product's own words (Uploads, Archive, Studios, Favorites).
- No violet or purple accents; blue is the only accent.
- No layout copied from a generic dashboard kit; Lucas's mockups set the structure.

## Elevation & Depth

Depth comes from rim + glow, not stacked shadows: default cards use `--nv-glow`; active and featured items use `--nv-glow-strong`. Floating prompts and the bottom nav add one soft drop shadow for lift.

## Do's and Don'ts

- **Do** wire every element to real API data, and leave out what has no backend.
- **Do** keep the K centred and the 7-slot nav intact.
- **Do** register any new frontend file in `cloudflare_build.py` (it copies only listed files).
- **Don't** add blur to tiles or cards, shrink tap targets below 44px, or introduce a second accent colour.
