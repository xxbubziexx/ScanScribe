# ScanScribe Web UI (React)

Production UI is bundled with Vite and served by FastAPI at **`/app/`** (see `app/main.py`). Client router basename: **`/app`**.

## Develop

```bash
cd app/frontend
npm ci
npm run dev
```

Vite proxies `/api` to `http://localhost:8000` — run the API separately.

## Production Build (embedded in Docker / local uvicorn)

```bash
cd app/frontend
npm ci
npm run build
```

Output: `app/frontend/dist/`. If `index.html` is missing, `/app/*` returns **503** with a build hint. Stage updated `app/frontend/dist/` when shipping frontend releases.

## Quality

```bash
npm run typecheck
npm run lint
npm run test
```

## v2.2.0 Highlights

- **Unified Design Tokens & Brand Identity (`src/styles/theme.css`):** Tightened `1–6px` squared radius scale across panels, buttons, and inputs; dedicated `Lexend` transcript font (`font-transcript`, `src/styles/components/base.css`); replaced UI emoji with crisp SVG line icons (`src/components/ui/Icon.tsx`) and added handheld-radio brand marks (`src/components/ui/ScanScribeLogo.tsx`).
- **Loading & Severity-Based Notifications:** Handheld radio buffering animation (`src/components/ui/RadioLoader.tsx`) and top-bar `NotificationBell` with severity badge escalation (`critical`/`warning`/`info`), severity filter pills, `Dismiss all`, pinned `CriticalAlertBanner`, and `Settings -> Notifications` (`NotificationsSettingsPanel.tsx`).
- **Mobile-First Ergonomics:**
  - `< 768px` portaled modal bottom sheets for all date/time pickers (`DatabaseDateRangePicker`, `DatabaseDateSinglePicker`, `TimeRangePicker`) with full-width `RangeCalendar` touch targets.
  - Collapsible secondary Filters drawer and transcript-first result cards on `/search`.
  - Portaled viewport-clamped `WidgetInfoTooltip` and `overflow-x: clip` root shell on `/insights` (preserving sticky `TopNav`).
  - Wrapped mobile layout on the OpenRouter Rate Limit banner and redesigned `/events/debug` outcome feed.
- **Database Workbench (`/data/*`) & Settings (`/settings`):** Full-bleed schema workbench with drag-resizable persisted columns, asc/desc sorting across all tables, multi-select talkgroup filter, inline NER span highlighting with legacy text-anchored fallback + **Highlight NER labels** toggle (`SpansTable` / `HighlightedTranscript`), first-run onboarding wizard (`/onboarding`), configurable File Metadata & Unit IDs tab, Simple/Advanced `StorageSettingsPanel.tsx` (including **Sanitize audio filenames** toggle for `storage.sanitize_audio_filenames`) with `InfoTooltip` helpers, `NotificationsSettingsPanel.tsx`, and merged `Settings -> Users & Access` tab.

## Routes & Structure

| Route | Component | Access |
|---|---|---|
| `/login`, `/register`, `/onboarding` | Auth & first-run setup wizard | Public / First-run |
| `/` | `CommandCenterPage` (Live map + feed) | Authenticated |
| `/dashboard` | `DashboardPage` (Audio feed + watcher telemetry) | Authenticated |
| `/insights` | `InsightsPage` (Stats, NER, anomalies, heatmap) | Authenticated |
| `/search` | `SearchPage` (Transcript & radio metadata search) | Authenticated |
| `/intel` | `IntelPage` (Conversational AI + Audio Deck) | Authenticated |
| `/events`, `/events/monitors`, `/events/debug` | Incident Tracker, monitor rules, pipeline debug | Authenticated (`monitors`/`debug` desktop admin) |
| `/data/logs`, `/data/classifications`, `/data/events`, `/data/dataset` | Database Workbench | Desktop Admin |
| `/settings` (`?tab=config\|metadata\|storage\|notifications\|users`) | YAML editor, metadata rules, storage, notifications, users | Desktop Admin |

## Layout & Mobile Guardrails

- Root layout (`src/styles/components/layout.css`) uses `100dvh` and `overflow-x: clip` (never `overflow-x: hidden`, which breaks `position: sticky` on `TopNav`).
- Floating overlays inside `backdrop-blur-sm` panels use `createPortal(..., document.body)` so `position: fixed` is never trapped.
- Administrative routes (`/data/*`, `/settings`, `/events/monitors`, `/events/debug`) are enforced desktop-only via `useAdminCapability()` (`< 768px` restricted to viewer capabilities).
- Legacy Jinja + static UI lives under **`archive/legacy-ui/`** (not deployed).
