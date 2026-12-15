# Home

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/JFLXCLOUD/NeXroll/main/assets/nexroll-logo-white.png" />
    <img src="https://raw.githubusercontent.com/JFLXCLOUD/NeXroll/main/assets/nexroll-logo-black.png" alt="NeXroll" width="380" />
  </picture>
</p>

**NeXroll** is a modern preroll management system for **Plex**, **Jellyfin**, and **Emby** with a beautiful web UI, powerful scheduling, and seamless media server integration.

**Web UI**: http://localhost:9393

[![Discord](https://img.shields.io/discord/1439077075117150313?label=Discord&logo=discord&logoColor=white)](https://discord.gg/nexroll)

## What's New in v2.6.1

- **NeX-Up's 4K and Best available quality download 4K trailers** when YouTube has them; they stopped at 1080p. Above 1080p YouTube's trailers are VP9 video, which some Plex players can't play as a preroll, so try one on your players first. See [Quality Settings](NeX-Up#quality-settings).
- **The Windows installer includes yt-dlp 2026.12.12.**

## What's New in v2.6.0

- **Library > Sound Correction evens out preroll volume.** It measures every preroll and levels the ones you pick to the same loudness, so none jumps out before the movie. Only the sound changes, and NeXroll keeps each original so **Restore original** puts it back. See [Sound Correction](Preroll-Library#sound-correction).
- **Schedules can run on a weekday of the month,** such as the 2nd Sunday of May for Mother's Day or every 2nd Saturday. See [A weekday of the month](Scheduling#a-weekday-of-the-month-mothers-day-the-2nd-saturday).
- **The schedule form shows when a schedule will run next** as you set its timing, before you save. See [Runs next](Scheduling#runs-next).
- **The Windows installer runs Python 3.14.11** with current packages, including yt-dlp 2026.12.6.

## What's New in v2.5.3

- **Returning TV shows get the new season's trailer,** not one from an earlier season, and a trailer downloaded again after **Delete** is really the new video. Until the new season's trailer is out, nothing is downloaded. See [Trailers for a new season](NeX-Up#trailers-for-a-new-season).

## What's New in v2.5.2

- **The Docker image runs Python 3.14,** the same version as the Windows installer, and the weekly image refresh now rebuilds it from scratch, so each week brings the newest Debian security updates and yt-dlp. Images are tested before they are published. See [Docker](Docker).
- **The YouTube PO-token provider is updated to 2.0.2** for security fixes in its dependencies; Windows installs offer **Update** in NeX-Up Settings. See [YouTube Downloads](NeX-Up#youtube-downloads-cookie-free).
- **Age-restricted trailers are reported as age-restricted,** not as a YouTube bot block. See [Why are my trailer downloads failing?](FAQ#why-are-my-trailer-downloads-failing)
- **NeX-Up uses only your own TMDB key,** since TMDB revoked the one NeXroll shipped. See [NeX-Up settings](NeX-Up#nex-up-settings).
- **Docker accepts time zone names such as `US/Eastern`,** which used to mean UTC, and running from source needs Python 3.11 or newer. See [Docker](Docker#schedules-running-at-wrong-time) and [Installation](Installation#python-manual).

## What's New in v2.5.1

- **NeX-Up Settings has the Include unmonitored switches again.** They went missing from the page in 2.2.0. Find them under **NeX-Up > Settings > Upcoming and retention**. See [NeX-Up settings](NeX-Up#nex-up-settings).

## What's New in v2.5.0

- **NeX-Up's trailer options do what they say.** Coming Soon trailers keep playing for Days visible after their movie or show arrives, every sync follows Include unmonitored movies, the release date preference and the storage limit, and a title you leave off the Coming Soon list stays off. See [Upcoming Releases](NeX-Up#upcoming-releases) and [Available Now!](NeX-Up#available-now).
- **The dashboard shows what is really playing,** and warns when the schedule showing has no prerolls or Plex hasn't taken a change. See [Reading the dashboard](Dashboard#reading-the-dashboard).
- **Plex's preroll list stays playable while things change:** a removed trailer stays until Plex lets go of it, a renamed or deleted preroll gets Plex a new list, and Apply asks before changing the list in the middle of someone's prerolls.
- **Connecting Plex sets up path mappings by itself,** and System health's **Fix it for me** repairs them in one click. See [Path Mappings](Path-Mappings#the-quick-way-221).
- **A schedule that wins with nothing to play now plays nothing.** Plex used to keep the previous schedule's prerolls. See [Standard, Exclusive and Blend](Scheduling#standard-exclusive-and-blend).
- **The setup wizard, Connect page and Sequence Builder tell you what really happened,** and the Builder won't save a block that has nothing to play.

## What's New in v2.4.0

- **Install updates from the web UI on Windows.** Settings > System > Install Update backs up the database, checks the download against GitHub and restarts NeXroll; Automatic Updates can do it at an hour you pick. Install 2.4.0 by hand once. See [Install Update](Configuration#install-update-windows).
- **Setup asks for your timezone,** and the Dashboard and Schedules pages say when NeXroll's differs from your device's. See [Timezone](Configuration#timezone).
- **Plugins without an API key are named while login is on,** with **Give it a key** on the Connect page. A later version will require the key. See [Authentication](Configuration#usernamepassword-authentication).

## What's New in v2.3.0

- **Security fixes.** With login on, read-only API keys can no longer make changes, backups fetched with a key leave out your keys, and preroll videos need a login. The Plex probe sends your token only to your own Plex server, and restores and Community downloads can no longer be pointed elsewhere. See [Authentication](Configuration#authentication).
- **More than one Radarr and Sonarr** in NeX-Up, for example a 1080p and a 4K one. See [More than one Radarr](NeX-Up#more-than-one-radarr).
- **Community Prerolls on Typical Nerds' new servers,** prerolls.uk with home.prerolls.uk as a backup. See [Servers](Community-Prerolls#servers).
- **Community matching compares file size and length,** so renamed files are found and lookalike names no longer link. See [Prerolls you already have](Community-Prerolls#prerolls-you-already-have).
- **Upload progress in Add Prerolls,** with Cancel, and files are sent once. See [Upload](Preroll-Library#upload).

## What's New in v2.2.9

- **Three new themes:** Silent Film, VHS Rewind and Screenplay, a light one. Terminal and Nocturne now change the whole look, not just the colors. See [Theme](Configuration#theme).
- **Coming Soon lists show "Available Now!" for TV shows** Sonarr has downloaded; it only ever worked for movies. See [Available Now!](NeX-Up#available-now).

## What's New in v2.2.8

- **Skip really skips.** A block set to Skip when its condition fails no longer plays on Jellyfin and Emby anyway, and a sequence with nothing to play empties Plex's list. See [Adding a condition](Advanced-Sequences#adding-a-condition).
- **Rewritten files play their new version** on Jellyfin and Emby: a regenerated Coming Soon list, or a preroll uploaded again under the same name. Update the plugin to 1.14.2.0 (Jellyfin 10.11, Emby) or 1.15.2.0 (Jellyfin 12).
- **Flow view:** hover a block to change its type or delete it. See [Flow view](Advanced-Sequences#flow-view).
- **Fallback filler can be one preroll.** See [Filler Category](Configuration#filler-category).
- **Fixes:** genre, tag, file path and audio blocks now play on Emby, saving filler settings no longer interrupts a schedule, and deleting the first block of an Else if chain keeps the chain.

## What's New in v2.2.7

- **A security update.** Anyone who could reach NeXroll could download files from it, its database included, and other websites could use it through your browser while login was off. Update soon, especially on Docker.
- **Community Prerolls:** filter and sort by length, one row per preroll across Plex, Jellyfin and Emby, better search, and an optional weekly index refresh. See [Filtering by length](Community-Prerolls#filtering-by-length) and [Platform versions](Community-Prerolls#platform-versions).
- **Every theme recolors the whole app.**
- **Docker:** run as a non-root user with `NEXROLL_RUN_AS_PUID`, and images are also tagged `2.2` and `2`. See [Docker](Docker#running-as-a-non-root-user).

## What's New in v2.2.6

- **Fixes for 2.2.5:** Plex no longer stops on a trailer when the preroll list changes between two prerolls, and Jellyfin and Emby switch to filler or a blend straight away on installs that also run Plex.

## What's New in v2.2.5

- **Random prerolls and trailers on Plex change every 3 minutes**, and filler and blended schedules no longer rewrite Plex every minute. See [Sequences](Sequences#how-often-random-picks-change).
- **Schedules can use the NeX-Up trailer categories:** every downloaded trailer is in *NeX-Up Movie Trailers* or *NeX-Up TV Trailers*. See [NeX-Up](NeX-Up#categories).
- **Saved Sequences shows which schedules use each sequence.**

## What's New in v2.2.4

- **Trailers in your language:** NeX-Up can download movie trailers in French, German, Spanish and other languages from TMDB, with your own free TMDB API key. See [NeX-Up](NeX-Up#trailer-languages).
- **A Plex playback guard you can set:** a movie already playing no longer holds up a schedule change, and the wait for one that just started is a setting. See [Configuration](Configuration#playback-guard-plex).
- **Docker images on GitHub's registry again** at `ghcr.io/jflxcloud/nexroll`. See [Docker](Docker).

## What's New in v2.2.3

- **Tag and File path conditions:** play a preroll only before movies with a tag such as IMAX, or whose file path contains some text. See [Advanced Sequences](Advanced-Sequences#an-imax-preroll-before-imax-movies-jellyfin--emby).
- **A Logs page that shows what went wrong:** scheduler and background problems appear under Events, and app.log can be read and downloaded in NeXroll. See [Configuration](Configuration#log-viewer).
- **Add a trailer yourself** from a YouTube link or a file, linked to the movie in Radarr. See [NeX-Up](NeX-Up#add-a-trailer-yourself).
- **A reworked Categories page and editor.** See [Preroll Library](Preroll-Library#the-categories-page).
- **Random rotation keeps moving** on Plex while music or a long movie plays, and remembers its place through restarts. See [Sequences](Sequences#how-often-random-picks-change).

## What's New in v2.2.2

- **Else if chains:** only the first matching block plays, for example one genre preroll per movie with a default for everything else. See [Advanced Sequences](Advanced-Sequences#else-if-first-match-wins).
- **NeX-Up trailers matched to the film's genre** on Jellyfin and Emby. See [NeX-Up](NeX-Up#matching-the-movies-genre).
- **Prerolls only on Plex's new Apple TV and iOS app:** **Turn off Plex trailers** on the Connect page. See [Connect](Connect).
- **Create a category where you need it**, and remove a saved server NeXroll can't reach. See [Preroll Library](Preroll-Library#categories) and [Connect](Connect#removing-a-server-nexroll-cant-reach).
- **Deleted prerolls clean themselves up**, and Refresh Library scans the disk. See [Preroll Library](Preroll-Library#troubleshooting).
- **Standard, Exclusive and Blend explained**, including how priority decides overlaps. See [Scheduling](Scheduling#standard-exclusive-and-blend).

## What's New in v2.2.0

### New in the stable release

- **Dashboard shortcuts and Library Trailers card:** conflict indicators open resolution directly; the new card shows local/downloaded trailer counts and starts Library Trailers sync. See [Dashboard](Dashboard#conflict-shortcuts).
- **Favorite pages:** use the sidebar star to save shortcuts that follow your signed-in user across devices. See [Favorites](Favorites).
- **Trailer rating restrictions:** choose allowed ratings per upcoming or library trailer block. Existing sequences keep their behavior; older trailers receive available ratings on their next NeX-Up sync. See [Sequences](Sequences#trailer-blocks-and-age-ratings).
- **Source-specific availability:** condition a Coming Soon or Now Available intro on Upcoming, Library, or the exact filters of **This / next trailer block**. See [Advanced Sequences](Advanced-Sequences#coming-soon-followed-by-now-available).
- **Schedule reliability and migration:** corrected Yearly recurrence, consistent Daily/Weekly/Monthly next-run dates, preserved older schedules, and clearer invalid-timing repair. See [Scheduling](Scheduling#upgrading-existing-schedules-to-220).
- **Live system health:** an unreachable media server shows Unhealthy with a reason, with automatic refresh and recovery. See [Dashboard](Dashboard#media-server-health-in-220).
- **Minimum Library Trailer targets:** try to keep a mix such as two G/PG and five horror trailers within the existing download limits, with overlap counted once and shortfalls reported. See [NeX-Up](NeX-Up#minimum-trailer-targets).
- **Stored audio-format conditions:** choose a demo based on the default/only track or any stored track in Jellyfin/Emby. Unknown metadata uses Otherwise. This does not identify the viewer's selected or transcoded audio. See [Advanced Sequences](Advanced-Sequences#stored-audio-format-jellyfin--emby).

### Scheduling

- **Holiday schedules land on the actual holiday.** Dates are derived from the next upcoming occurrence when you save, and roll into next year once this year's has passed. Country and holiday are now pickers showing what will really resolve, instead of free text matched by exact name.
- **Conflicts and overlap on the calendar.** A banner counts open conflicts in the next 30 days and links to the Conflicts page, and each schedule shows whether it is Exclusive or Blends.
- Disabled schedules no longer appear on the calendar as though they will run.

### NeX-Up and the Generator Studio

- **Poster views** for Upcoming releases and Your Trailers, alongside list and calendar.
- **Trailer storage in first-run setup**, on both Windows and Docker, with a check telling you whether your media server will actually be able to open files there.
- **Animated theme backdrops** in rendered Coming Soon lists, not just in the preview.
- **Text size and per-role colours** — heading, titles, dates, and "Available Now!" each have their own control.
- **Match a preroll's length to its soundtrack**, so an uploaded track plays in full.
- Sequence Builder gained controls for how many prerolls a category block plays and in what order; generated content is one block type instead of two.

### Community Prerolls

- **Multi-select and bulk download**, paced to stay polite to the community server.
- Duration and file size are resolved on demand instead of always reading "Unknown".

### Setup and recovery

- **Path Mappings in first-run setup** for Docker installs, with your real container mounts offered as one-click choices.
- **Sign in with Plex from inside the wizard**, rather than being sent away from it.
- **Run Setup Wizard** from Settings → System to walk through setup again without resetting anything.
- **Backups now include every setting** — connections, path mappings, NeX-Up and generator defaults, dashboard layout — so a restore on a new machine comes back configured. System backups also carry generated prerolls and brand assets.

### Media servers

- **Connect more than one media server.** Plex, Jellyfin and Emby can all be connected at once, and whatever you schedule plays on every one of them. See [Connect](Connect#using-more-than-one-server).

### Fixed

- Trailer downloads on the Windows installer, which shipped a five-month-old yt-dlp that YouTube had moved past.
- The schedule wizard creating the schedule when you clicked Continue.
- The PO-token provider offering "Install" when it was already installed, and repairing itself if a previous install left it broken.

## Platform highlights (v2)

- **New "Arr-style" interface** — a collapsible sidebar with built-in search and per-section accent colors, a redesigned dashboard with quick-action tiles, and a **first-run onboarding wizard**. Every page is deep-linkable, so the URL always reflects where you are (refresh-safe, Back/Forward works).
- **Community Prerolls** — search and **Browse** the Typical Nerds community library by category, platform, creator, and upload date, with **pagination**, and download prerolls in one click (optionally straight into a category).
- **Cookie-free YouTube downloads** — NeX-Up uses a built-in **PO-token provider** to clear YouTube's "not a bot" wall, downloads trailers in a **Plex-friendly H.264** format, and keeps each trailer until its movie has actually released.
- **Factory Reset** — return NeXroll to a fresh-install state from the UI; pick exactly what to wipe.
- **Stronger security** — "Require Login" now protects the **entire API**, not just the web UI.
- **One-click plugin install** — download the Jellyfin plugin package straight from the Connect page, and set its playback options (Max Intros, movies/episodes) from NeXroll.
- **Quality-of-life** — automatic **log redaction** (API keys and IPs scrubbed on export), a **Storage Usage** view, real **Backup/Restore progress**, and reliable thumbnails.

> **Upgrading from v1.x is safe** — your data carries over and the first-run wizard is skipped automatically.

## Key Features

### Modern Interface (v2)
- **Collapsible Arr-style sidebar** with built-in search across every page and setting
- **Per-section accent colors** so you always know where you are
- **First-run onboarding wizard** that walks new installs through setup
- **Redesigned dashboard** with quick-action tiles and a weekly calendar preview
- **Deep-linkable URLs** for every page — refresh-safe, Back/Forward works

### Community Prerolls
- **Search** the Typical Nerds community preroll library (fast local index)
- **Browse** by category, platform, creator, and upload date
- **Pagination** to page through the full library, not just the first results
- **One-click download** with optional rename and add-to-category
- Fair Use Policy acceptance to protect the community source

### Preroll Management
- Upload multiple preroll videos with metadata and tags
- Automatic thumbnail generation (FFmpeg)
- Bulk operations and multi-select workflow
- Import existing preroll folders without moving files
- Video quality dashboard with resolution breakdown
- Batch video scaling (1080p, 720p, 480p)

### Smart Scheduling
- **Date Ranges**: Set start/end dates for seasonal prerolls
- **Time Restrictions**: Limit schedules to specific hours (e.g., 10pm-3am for mature content)
- **Exclusive Mode**: One schedule takes over completely
- **Blend Mode**: Multiple schedules combine their prerolls
- **Priority & Win/Lose Logic**: Control which schedule wins during overlaps
- **Fallback Category**: Per-schedule default when a schedule ends
- **Filler Category**: Global fallback when no schedules are active
- **Conflict Detection**: Visual warnings for overlapping exclusive schedules

### Calendar Visualization
- **Year View**: See your entire preroll schedule at a glance
- **Month/Week Views**: Detailed daily breakdowns with schedule info
- **Conflict Detection**: Visual indicators for overlapping schedules
- **Today Indicator**: Always know what's currently active
- **Weekly Calendar Preview**: Dashboard mini-calendar for quick overview

### NeX-Up - Trailer Integration
- **Radarr & Sonarr Integration**: Automatically discover and download trailers for upcoming releases
- **Cookie-free YouTube downloads**: A built-in PO-token provider clears YouTube's "not a bot" wall (cookie files still supported as a fallback)
- **Plex-friendly format**: Trailers download as H.264 so they play as prerolls instead of silently failing on AV1
- **Release-date options**: Choose digital / physical / theatrical (or Digital Only), with retention measured from the release date so trailers aren't removed before the movie is out
- **Coming Soon List Generator**: Dynamic video prerolls with grid or list layouts, color customization, and poster artwork
- **Dynamic Preroll Generator**: Create custom "Coming Soon to [Your Server]" intro videos
- **Sequence Builder Presets**: Quick templates for theater-style experiences
- **Auto-Cleanup**: Automatically removes trailers once content has released and landed in your library

### Sequences
- **Sequence Builder**: Visually construct preroll playlists from blocks
- **Random & Fixed Blocks**: Mix randomized category picks with specific prerolls
- **Export/Import**: Share sequences as `.nexseq` files
- **Schedule Integration**: Use sequences directly in schedules

### Authentication & Security
- **API Key System**: Generate scoped API keys for external access
- **User Accounts**: Optional username/password authentication with login page
- **Session Management**: Secure sessions with configurable expiration
- **Audit Log**: Track authentication events
- **External API**: Access NeXroll data programmatically with API keys

### Holiday Presets
- 32 built-in holiday presets (Halloween, Christmas, Valentine's Day, etc.)
- One-click initialization creates categories and date ranges
- Holiday Browser to download community prerolls

### Media Server Integration
- **Plex**: Direct API integration with path translation support
- **Jellyfin**: Preroll injection via NeXroll Intros plugin — download the plugin straight from the Connect page, auto-detect it, and push its config (URL, API key, path mapping, Max Intros, movies/episodes) remotely
- **Emby**: Preroll injection via NeXroll Intros plugin with Cinema Mode integration
- **Several servers at once**: connect Plex, Jellyfin and Emby together and the same schedules apply to all of them
- **No shared mount required**: the plugin streams and caches prerolls from NeXroll, so it works even when the media server can't see the files directly
- Secure credential storage with encryption

### System & Administration
- **Enhanced Logging**: View, search, filter, and export logs in the web UI — with **automatic redaction** of API keys and IP addresses on export/copy
- **Factory Reset**: Return NeXroll to a fresh-install state from the UI, choosing exactly what to wipe
- **Storage Usage**: See how much space prerolls, trailers, and thumbnails are using
- **Update Notifications**: Configurable update checking with changelog display
- **System & Files Backup**: Complete backup including database, prerolls, and thumbnails — with live progress on backup and restore
- **Video Scaling**: Batch transcode prerolls to target resolutions

### Deployment Options
- **Windows Installer**: One-click setup with optional Windows Service and System Tray
- **Docker**: Official images for AMD64 and ARM64
- **Unraid**: Community Applications template available

## Installation

### Windows
Download the latest installer from [Releases](https://github.com/JFLXCLOUD/NeXroll/releases)

### Docker
```bash
docker pull jbrns/nexroll:latest
```

### Unraid
Search for "NeXroll" in Community Applications

## Quick Links

- [Installation Guide](https://github.com/JFLXCLOUD/NeXroll/wiki/Installation)
- [Getting Started](https://github.com/JFLXCLOUD/NeXroll/wiki/Getting-Started)
- [Docker Setup](https://github.com/JFLXCLOUD/NeXroll/wiki/Docker)
- [Configuration](https://github.com/JFLXCLOUD/NeXroll/wiki/Configuration)
- [Connect (Plex, Jellyfin, Emby)](https://github.com/JFLXCLOUD/NeXroll/wiki/Connect)
- [Dashboard](https://github.com/JFLXCLOUD/NeXroll/wiki/Dashboard)
- [Preroll Library](https://github.com/JFLXCLOUD/NeXroll/wiki/Preroll-Library)
- [Scheduling Guide](https://github.com/JFLXCLOUD/NeXroll/wiki/Scheduling)
- [NeX-Up (Trailers)](https://github.com/JFLXCLOUD/NeXroll/wiki/NeX-Up)
- [Community Prerolls](https://github.com/JFLXCLOUD/NeXroll/wiki/Community-Prerolls)
- [Sequences](https://github.com/JFLXCLOUD/NeXroll/wiki/Sequences)
- [Path Mappings](https://github.com/JFLXCLOUD/NeXroll/wiki/Path-Mappings)
- [Backup and Restore](https://github.com/JFLXCLOUD/NeXroll/wiki/Backup-and-Restore)
- [API Documentation](https://github.com/JFLXCLOUD/NeXroll/wiki/API)
- [Troubleshooting](https://github.com/JFLXCLOUD/NeXroll/wiki/Troubleshooting)
- [Jellyfin Setup](https://github.com/JFLXCLOUD/NeXroll/wiki/Jellyfin)
- [Emby Setup](https://github.com/JFLXCLOUD/NeXroll/wiki/Emby)
- [FAQ](https://github.com/JFLXCLOUD/NeXroll/wiki/FAQ)

## Support

If NeXroll is helpful, consider supporting ongoing development:

[![Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/j_b__)

## License

MIT License. See [LICENSE](https://github.com/JFLXCLOUD/NeXroll/blob/main/LICENSE) for details.
