# Changelog

## [2.6.1] - 12-15-2026

> One NeX-Up fix: the 4K and Best available trailer quality settings download 4K trailers instead of stopping at 1080p.

### Upgrading

- **Windows: Settings > System > Install Update** installs 2.6.1, or run the installer over your existing install.
- **No plugin update is needed.** No settings or database changes.

### Changed

- **The Windows installer includes yt-dlp 2026.12.12** (2.6.0 had 2026.12.6).

### Fixed

- [#59](https://github.com/JFLXCLOUD/NeXroll/issues/59): **NeX-Up's 4K and Best available quality download 4K trailers** when YouTube has them; they stopped at 1080p. Above 1080p YouTube's trailers are VP9 video, which some Plex players can't play as a preroll.

## [2.6.0] - 12-09-2026

> Sound Correction evens out preroll volume, and schedules can run on a weekday of the month, such as the 2nd Sunday of May for Mother's Day, with a preview of when they run next.

### Upgrading

- **Windows: Settings > System > Install Update** installs 2.6.0, or run the installer over your existing install.
- **Docker: `:2.5` stays on 2.5.3.** Use `:2.6`, `:2` or `latest` for this release.
- **No settings to change and no plugin update.** A table for loudness figures and the target loudness setting are added on first start. Nothing is leveled until you choose to.

### Added

- [#55](https://github.com/JFLXCLOUD/NeXroll/issues/55): **Library > Sound Correction** measures every preroll and levels the ones you pick to the same loudness (-24 LUFS by default), so none plays much louder or quieter than the rest. Only the sound changes, and NeXroll keeps the original so Restore original puts it back.
- **Schedules can run on a weekday of the month,** such as the 2nd Sunday of May for Mother's Day (Yearly) or every 2nd Saturday (Monthly), including the last one in the month.
- **The schedule form shows when a schedule will run next** as you set its timing, before you save.

### Security

- **The Windows installer moves to Python 3.14.11** with CPython's security fixes and current packages, including yt-dlp 2026.12.6 (2.5.3 had 2026.11.23). The Docker image runs Python 3.14.11 too.
- **The frontend's build tools are updated to patched releases** (security advisories in build-time packages).

## [2.5.3] - 11-30-2026

> One NeX-Up fix: returning TV shows get the new season's trailer instead of an earlier one, and a trailer you download again really is the new video.

### Upgrading

- **Windows: Settings > System > Install Update** installs 2.5.3, or run the installer over your existing install.
- **No plugin update is needed.** No settings or database changes.

### Changed

- **The Windows installer includes yt-dlp 2026.11.23** (2.5.2 had 2026.10.26).

### Fixed

- [#53](https://github.com/JFLXCLOUD/NeXroll/issues/53): Returning TV shows got an earlier season's trailer, and a trailer downloaded again after Delete could come back as the old video. NeX-Up now downloads only the new season's own trailer (none until it is out) and saves a re-download under a new name.

## [2.5.2] - 11-23-2026

> A security and upkeep update: the Docker image moves to Python 3.14 and its weekly refresh really rebuilds it, the YouTube PO-token provider gets its security fixes, and NeX-Up tells age-restricted trailers apart from YouTube's bot block.

### Upgrading

- **Windows: Settings > System > Install Update** installs 2.5.2, or run the installer over your existing install.
- **Docker: the image runs Python 3.14** instead of 3.12. Nothing to change.
- **Running from source needs Python 3.11 or newer.** 3.10 reached end of life in October.
- **No plugin update is needed.** No settings or database changes.

### Security

- **The Docker image runs Python 3.14,** the same version as the Windows installer, with CPython security fixes that 3.12 no longer gets.
- **The weekly Docker refresh rebuilds the image from scratch.** In weeks when Docker's Python base image hadn't changed, it published the same image again, without the newest Debian security updates or yt-dlp.
- **The YouTube PO-token provider is updated to 2.0.2** (security fixes in its dependencies). Windows installs offer Update in NeX-Up Settings; Docker images include it.
- **Updated libraries.** The Windows installer moves to Python 3.14.10 with current packages, including yt-dlp 2026.10.26 (2.5.1 had 2026.8.19).

### Changed

- **Docker images are tested before they are published,** the weekly refresh included: if a new release of a dependency breaks NeXroll, the previous image stays in place.

### Fixed

- **Age-restricted trailers are reported as age-restricted,** not as a YouTube bot block, so the Sync button no longer asks to re-export cookies for them.
- **NeX-Up no longer calls TMDB with NeXroll's old built-in key,** which TMDB revoked. Add your own free key in NeX-Up Settings for more trailer sources and trailer languages.
- **Docker: time zone names such as US/Eastern and Canada/Eastern are recognized.** The image quietly used UTC for them, so dates and the Available Now cut-off changed over at the wrong hour.

## [2.5.1] - 11-12-2026

> One fix for NeX-Up Settings: the Include unmonitored switches are back.

### Upgrading

- **No plugin update is needed.** No settings or database changes.

### Fixed

- **NeX-Up Settings has the Include unmonitored movies and Include unmonitored TV shows switches again.** They went missing from the page in 2.2.0, so the setting could not be changed; whatever it was set to before then stayed in effect.

## [2.5.0] - 11-11-2026

> NeX-Up's trailer options now do what they say, the dashboard shows what is really playing, and Plex's preroll list stays playable while things change. Also: connecting Plex sets up path mappings by itself, and the setup wizard, Connect page and Sequence Builder tell you what really happened.

### Upgrading

- **A schedule, blend or filler that wins with nothing to play now plays nothing.** Plex used to keep playing the previous schedule's prerolls. Add prerolls to it, or switch it off, if that is not what you want.
- **Windows: Settings > System > Install Update** installs 2.5.0 on 2.4.0, or run the installer over your existing install.
- **Docker: `:2.4` stays on 2.4.0.** Use `:2.5`, `:2` or `latest` for this release.
- **No settings to change and no plugin update.** A table for Coming Soon exclusions and an arrival date on NeX-Up trailers are added on first start; titles you excluded stay excluded.

### Added

- **Connecting Plex sets up path mappings by itself** when NeXroll finds your preroll folder on the Plex server. When Plex can't open your prerolls, System health's **Fix it for me** does the same in one click.
- **Any upcoming title can be left off the Coming Soon list,** with or without a trailer, and stays off after its trailer is removed.
- **NeX-Up Settings has a storage limit control again.**

### Changed

- **The dashboard shows what is really playing:** each schedule's playback mode and enabled preroll count, and a warning when the schedule showing has no prerolls, a blended schedule is left out, or Plex hasn't taken a change. It loads quickly with a server down and says "Checking" instead of "Not connected" while it loads.
- **Path Mappings says up front whether there is anything to do,** finds the folders by itself when Plex can't open your prerolls, and keeps the manual rules folded away until you want them.
- **Apply on a category or sequence, and the external API, ask before changing Plex's list in the middle of someone's prerolls.**
- **Coming Soon trailers keep playing for Days visible after their movie or show arrives,** instead of being removed at the next sync, and the Upcoming page keeps a movie downloaded early as Available Now.
- **The Sequence Builder marks blocks that have nothing to play and won't save until they are fixed,** keeps unsaved work when you leave, and has **Back to schedule** when opened from a schedule.
- **The setup wizard follows your theme, works with the keyboard and warns before leaving a step with unsaved details;** its last step shows what is really set up.
- **NeXroll API keys are kept in UI backups** (as hashes, never the key), so scripts and plugin keys keep working after moving to a new install.
- **Jellyfin and Emby follow a schedule's Sequential playback setting.**
- **Small text across the app is larger,** and messages such as "Schedule name is required" show even with notifications turned off.
- **Community Prerolls: the bulk download bar stays on screen while you scroll.**

### Fixed

- **Plex could miss a trailer** when the preroll list changed between two items of a movie that had just started. A removed trailer now stays on disk until Plex's list no longer has it.
- **A blend got stuck on a schedule whose category is empty,** so Plex kept the previous list all day. That schedule is now left out.
- **A preroll in Plex's list that was renamed, moved, replaced or deleted stayed in the list,** as did old paths after the path mappings changed; Plex now gets a new list within a minute. Coming Soon lists and generated prerolls are swapped in only once fully rendered.
- **The external API's apply-category ignored path mappings** and included disabled prerolls, and the Scheduler tile's Last applied could show a list Plex never took.
- **The automatic movie trailer sync ignored Include unmonitored movies, the release date preference and the storage limit,** and didn't download a trailer again when its file was deleted. Coming Soon lists ignored Include unmonitored movies, and the list preview ignored the Available Now limit.
- **A trailer whose release date moved was removed early and downloaded again;** trailers now follow the current date in Radarr and Sonarr.
- **TV trailers:** Maximum stored trailers didn't hold across syncs, the automatic sync removed them 5 days after a premiere instead of after Days visible, and a failed download was never tried again. Re-releases of older movies no longer get trailers.
- **The setup wizard reported Radarr, Sonarr or a storage folder as connected or saved when they failed.** Connecting Emby or Plex to a wrong address gives a plain message, and changing the preroll folder no longer fails on some Windows installs after it was saved.
- **The Connect page didn't say when the Jellyfin or Emby plugin is set up for another NeXroll;** it now warns and asks before taking it over. The plugin's API key is no longer sent to the browser, an Emby plugin address NeXroll repaired is no longer reported as "Plugin Not Found", and the Plex token instructions are correct.
- **A Database restore could turn sign-in on for an install with no accounts,** and hand-added NeX-Up trailers were left out of the System Backup.

## [2.4.0] - 11-05-2026

> Windows installs can now install updates from Settings > System, or on their own at an hour you pick. Also: setup asks for your timezone and NeXroll says when it differs from your device's, and with login on NeXroll names Jellyfin and Emby plugins that connect without an API key.

### Upgrading

- **Windows: install 2.4.0 by hand.** It is the first version that can update itself; from then on, **Settings > System > Install Update** installs new versions.
- **Docker: `:2.3` stays on 2.3.0.** Use `:2.4`, `:2` or `latest` for this release. Docker installs update the same way as before.
- **With login on, give each Jellyfin and Emby plugin an API key** if NeXroll says it has none. Plugins still work without one for now; a later version will require it. No plugin update is needed.
- **No settings to change.** Automatic updates stay off until you turn them on.

### Added

- **Install Update (Windows).** **Settings > System > Install Update** backs up the database, downloads the release from GitHub, checks it against GitHub's SHA-256, installs it and restarts NeXroll the way it was running. **Automatic Updates** (off by default) do the same at an hour you pick, once a release is as old as you choose (3 days by default), and wait while something is playing.
- **Plugins without an API key are named while login is on,** on the Jellyfin or Emby page under Connect and in System health. **Give it a key** saves one into the plugin and keeps its other settings.

### Changed

- **The frontend's build tools are updated to patched releases** (security advisories in build-time packages).

### Fixed

- **Emby: saving the plugin from the Connect page reset its Movies/Episodes, Max Intros and timeout settings,** and a plugin without an API key showed as missing.

### Issues resolved

- [#50](https://github.com/JFLXCLOUD/NeXroll/issues/50): Schedules ran hours off on an install whose timezone was never set (still UTC). Setup now asks for it, and the Dashboard and Schedules pages offer to switch when NeXroll's timezone differs from your device's.

## [2.3.0] - 11-02-2026

> A security update: with login on, a read-only API key could change anything and download the full backup, and NeXroll could be made to send your Plex token to another address. Also: more than one Radarr and Sonarr in NeX-Up, Community Prerolls on Typical Nerds' new servers, better Community matching, and upload progress in Add Prerolls.

### Upgrading

- **Update soon** (see Security). No plugin update is needed.
- **Read-only API keys can no longer change anything.** A script or dashboard that makes changes with a read-only key needs a Full Access key.
- **With login on, preroll videos and thumbnails need a login or an API key.** NeXroll's own pages and the Jellyfin and Emby plugins are not affected.
- **Docker: `:2.2` stays on 2.2.9.** Use `:2.3`, `:2` or `latest` for this release.
- **No settings to change.** Two tables are added on first start, for extra Radarr and Sonarr servers.

### Security

- **A read-only API key could make changes** while login was on, including taking the system backup with every key, password hash and login session in it. Read-only keys now only read.
- **The Plex probe sent your saved Plex token to any address it was given.** With login off, any device on your network or a web page you visited could trigger it. The token now goes only to your saved Plex server.
- **A crafted backup could write files into any folder NeXroll can write to** when restored. NeX-Up files from a backup now always go into NeXroll's own NeX-Up folder.
- **Backups fetched with an API key still held the Plex token and the Jellyfin, Emby, Radarr, Sonarr and TMDB keys** in their settings. They are now left out, and restoring such a backup keeps the keys you have.
- **With login on, preroll videos and thumbnails could be fetched without signing in.**
- **Community downloads fetched whatever address the request named.** They now always come from the Community server in use, and files over 1 GB are refused.
- **Linux: secrets.json could be read by every user on the machine.** It is now readable by its owner only.

### Added

- **More than one Radarr and Sonarr in NeX-Up,** for example a 1080p and a 4K one, under NeX-Up > Connections. Upcoming, the Coming Soon list, trailer syncs and Library Trailers read every server, and a movie or show on more than one appears once.

### Changed

- **Community Prerolls follows Typical Nerds' new servers** (prerolls.uk, with home.prerolls.uk as a backup). A saved USA server switches to the main server with a notice, previews and downloads come from the server in use, and the gap between downloads follows each server's setting.
- **Matching your prerolls to Community Prerolls compares file size and length,** so renamed files are found and different prerolls with similar names are no longer linked. NeX-Up trailers and other videos NeXroll made are never matched. Match Existing Prerolls and Rematch All show their progress, and Rematch All keeps your links if it can't finish.
- **Add Prerolls shows upload progress** for each file and the whole upload, with Cancel. Files are sent once instead of twice, ones already in the library are skipped, and the category list shows every category, scrolls and works from the keyboard.

### Fixed

- **Community downloads failed on an index built on the USA server,** which has gone. They no longer need a new index.
- **Evening TV premieres in the Americas showed a day late.** They now show the network's air date.
- **"Include Unmonitored TV Shows" never worked** for the Coming Soon list and the Upcoming page.
- **Library Trailers removed its trailers when Radarr couldn't be reached** during a sync.

## [2.2.9] - 10-28-2026

> Three new themes: Silent Film, VHS Rewind and Screenplay, a light one. Terminal and Nocturne now change the whole look, not just the colors. Also: Coming Soon lists show "Available Now!" for TV shows.

### Upgrading

- **No settings to change and no plugin update.** Themes are in Settings > General > Theme.

### Added

- **New themes.** Silent Film: black and white, title cards and an iris between pages. VHS Rewind: a VCR's on-screen display and marker-labelled titles. Screenplay (light): Courier on white, scene headings, and each section on its own colored revision page.

### Changed

- **Terminal and Nocturne are full themes.** Terminal is a green phosphor screen with DOS prompts and scanlines; Nocturne a moonlit night with frosted panels.

### Fixed

- **Coming Soon lists now show "Available Now!" for TV shows Sonarr has downloaded** (it only ever worked for movies).

## [2.2.8] - 10-26-2026

> Skip in a sequence now really skips: Jellyfin and Emby could play the skipped block anyway. Also: a regenerated Coming Soon list, or a preroll uploaded again, plays its new version on Jellyfin and Emby; Flow view can change or delete a block on the canvas; and fallback filler can be a single preroll.

### Upgrading

- **Update the Jellyfin or Emby plugin** to 1.14.2.0 (Jellyfin 10.11 and Emby) or 1.15.2.0 (Jellyfin 12) so files NeXroll rewrites play their new version. A plugin installed from the NeXroll repository updates itself; for Emby, download it again from Connect. Older plugins keep working as before.
- **Plex:** a sequence whose blocks are all skipped now empties Plex's preroll list instead of leaving the previous schedule's prerolls in it. Genre, tag, file path and audio blocks are always skipped on Plex, which never says what is starting.
- **No settings to change.** One settings column is added on first start.

### Added

- **Edit and Delete in Flow view.** Hover a block to change its type or delete it. An Otherwise can be changed or turned into a Skip, and a Skip can be given something to play. On touch screens the buttons show on the selected block.
- **Fallback filler can be one preroll,** picked from your library by name.

### Changed

- **The Generator page header is one compact row.**

### Fixed

- **A block set to Skip could still play on Jellyfin and Emby.** When every block was skipped, NeXroll fell back to the schedule's category, which is the first category block's, so the skipped block played anyway. Plex kept the previous schedule's list.
- **Jellyfin and Emby kept playing the old version of a file NeXroll rewrote,** such as a regenerated Coming Soon list or a preroll uploaded again under the same name, and Jellyfin showed the old length (needs the updated plugin).
- **Genre, tag, file path and audio blocks never played on Emby.** Emby plays only files it has downloaded ahead of time, and it was never given the files for those blocks.
- **Saving filler settings during a schedule** switched every server to the filler until the next minute.
- **Deleting the first block of an Else if chain** joined the rest of the chain to the block above it, so they never played.
- **Generated and Coming Soon fillers and Clear Prerolls When Inactive** could change Plex's list between two prerolls and stop Plex on the next one. They now wait, like every other change.
- **Windows: the update notice could offer a release you already had,** and a preroll folder picked in the installer was ignored. The installer skipped writing its version and folders.
- **Smaller:** Jellyfin-only installs re-applied a sequence with nothing to play every minute, the dashboard showed nothing while a generated preroll filler ran, and choosing "-- Select --" for a filler category failed to save.

## [2.2.7] - 10-16-2026

> A security update: anyone who could reach NeXroll could download files from it, its database included, and other websites could use it through your browser. Also: length filters and one row per preroll in Community Prerolls, themes that recolor the whole app, and a Windows installer on Python 3.14.

### Upgrading

- **Update soon, especially on Docker** (see Security). No plugin update is needed.
- **Password reset only works sent straight to localhost** on the NeXroll machine, as the sign-in screen shows. Through a reverse proxy or tunnel it is refused.
- **Pages on other sites can reach only the plugin and /external/ routes**, the latter with an API key. Scripts and other servers are not affected.
- **Docker: PUID and PGID take effect only with NEXROLL_RUN_AS_PUID=true** (Unraid: Run as PUID/PGID). Without it nothing changes.
- **The Windows installer needs Windows 10 or 11 (64-bit).**

### Security

- **Anyone who could reach NeXroll could download files from it,** including the database with your Plex token and server keys, even with login on. The links the Jellyfin and Emby plugins stream prerolls from were signed with a key anyone could work out, the same on every Docker install, and served any file. Each install now has its own random key, and only videos are served.
- **Jellyfin and Emby plugin setup didn't need login.** Anyone who could reach NeXroll could point the plugin at another server and collect a new API key. It now needs a signed-in user; the routes the plugins call are unchanged.
- **Other websites could use NeXroll through your browser while login was off.** NeXroll now answers other sites only on the plugin and /external/ routes, and refuses changes a browser marks as coming from another site.
- **Password reset and the local admin shortcuts trusted requests relayed by a proxy on the same machine.** They now accept only requests sent straight to localhost.
- **The current-preroll preview could play any video on the machine by its path.** It now plays only files NeXroll lists.
- **Updated libraries.** The Windows installer moves from Python 3.10.11, which no longer gets fixes, to 3.14, with updated starlette, python-multipart, Pillow and urllib3. The Docker image patches basic-ftp in the YouTube PO-token provider and takes Deno from its official image.

### Added

- **Filter Community Prerolls by length** (presets or a custom range) and sort shortest or longest first. Lengths are read from the files in the background after an index build.
- **One row per preroll across Plex, Jellyfin and Emby** in Community Prerolls, with a chip per version. The download dialog ticks the versions for your connected servers, and previews switch between them.
- **Weekly index refresh** for Community Prerolls, off unless you turn it on.
- **Docker: run as a non-root user** with NEXROLL_RUN_AS_PUID (see Upgrading).

### Changed

- **Every theme recolors the whole app,** section colors, buttons and sidebar included.
- **Community search lists direct matches first,** and related words match whole words only ("turkey" no longer finds Fallout).
- **Community Prerolls uses the standard page layout,** shows the same file stored in two folders once, tidies titles, and keeps an index older than a week working while it asks for a refresh.
- **Connect's server cards share one height.**

### Fixed

- **The trash emptied early or late** by your time zone's offset from UTC.
- **Community result rows squashed the title to nothing on phones.**

### Issues resolved

- [#46](https://github.com/JFLXCLOUD/NeXroll/issues/46): Docker images are also tagged with their minor and major version (for example 2.2 and 2).

## [2.2.6] - 10-12-2026

> Two fixes for 2.2.5: Plex no longer stops on a trailer when NeXroll updates the preroll list between two prerolls, and Jellyfin and Emby switch to filler or a blend at once on installs that also run Plex.

### Upgrading

- **No plugin update is needed.** No settings or database changes.

### Fixed

- **Plex could stop on the second trailer.** Plex reports nothing playing for a moment between two prerolls, and a preroll change that landed then left Plex looking for a trailer that was no longer in the list. NeXroll now keeps holding changes through that gap.
- **On installs with Plex and Jellyfin or Emby,** while a Plex movie was in its prerolls, Jellyfin and Emby kept playing the schedule that had ended instead of switching to filler or to the next blended schedule.

## [2.2.5] - 10-11-2026

> Random prerolls and trailers on Plex change every 3 minutes, filler and blended schedules stop rewriting Plex every minute, and a schedule set to a NeX-Up trailer category plays your trailers.

### Upgrading

- **No plugin update is needed.**
- **Downloaded NeX-Up trailers join their trailer category** on first start, so the category's count goes up.

### Changed

- **Random picks on Plex change every 3 minutes** instead of 10, for random blocks, random NeX-Up and Library Trailers blocks, and conditions. A sequence of fixed blocks is written to Plex once.
- **Blended schedules take turns every 3 minutes** instead of switching most minutes.
- **Routine rotations stay off the Logs page's Events.** They are still in app.log.

### Fixed

- **A schedule set to the NeX-Up Movie Trailers or TV Trailers category played nothing.** Trailers downloaded by a sync weren't added to the category, and the warning blamed "no media server configured".
- **Filler rewrote Plex every minute** and logged it each time, and a random filler sequence picked again every minute.
- **A sequence schedule that won back from another one** kept the other schedule's prerolls until its next rotation.
- **A change held for playback could wait 5 more minutes** after the movie was past its prerolls.
- **With Jellyfin or Emby also set up,** a rotation Plex didn't take waited for the next one.
- **Saved Sequences showed "0 schedules"** for every sequence.

## [2.2.4] - 10-10-2026

> Trailers in your language, a Plex playback guard you can set and that no longer waits on movies already playing, Docker images on GitHub's registry again, and quieter logs.

### Upgrading

- **No plugin update is needed.**
- **Docker:** images are published to `ghcr.io/jflxcloud/nexroll` as well as Docker Hub, labelled with this repository so Renovate can show release notes.
- **Trailer languages need your own TMDB API key.** TMDB no longer accepts the key built into NeXroll. A key is free from your TMDB account under Settings > API; paste it in NeX-Up > Settings.

### Added

- **Trailer language** in NeX-Up > Settings. Movie and Library Trailers downloads prefer TMDB's trailers in French, German, Spanish, Italian, Portuguese and seven other languages, with regional versions such as French (Canada) and Spanish (Latin America). Without one, use the English trailer or skip the movie until a later sync.
- **Playback Guard** in Settings > General: how long a Plex movie that just started holds back a preroll change, from 5 to 60 minutes, or off.

### Changed

- **A Plex movie already playing no longer holds up a schedule change or rotation.** NeXroll checks that the movie's position is moving and applies the change within a minute, instead of waiting out the full 20 minutes.
- **NeX-Up Settings offers the YouTube downloader update** when it is out of date, instead of showing it as installed.
- **The alternate trailer search** lists TMDB's trailers in your language first.

### Fixed

- **A change waiting for playback was logged as a failure.** "Plex re-apply failed" and "Failed to reapply prerolls to Plex" repeated every few minutes while NeXroll was only waiting for a movie to finish its prerolls.
- **Movie trailer downloads ignored your TMDB API key,** so they only ever tried Radarr's trailer.
- **Test key on NeX-Up Settings** wrapped onto two lines, never showed its result, and with no key entered reported the built-in key as rejected.

## [2.2.3] - 10-06-2026

> Tag and file path conditions for prerolls like IMAX, a Logs page that shows what went wrong, an easier way to add a trailer yourself, a reworked Categories page, and fixes for random rotation and phone layouts.

### Upgrading

- **No plugin update is needed.** Tag and file path conditions use the plugin you have.
- **Docker:** app.log now lives in `/data/logs`, so it survives image updates. Earlier versions kept it inside the container.
- **Logs:** older versions recorded every page load. Those entries are hidden; **Clear page loads** on the Logs page deletes them.

### Added

- **Tag and File path conditions** (Jellyfin and Emby). Play a block only when the movie has a tag, such as IMAX, or when its file path contains some text, such as `IMAX` or `2160p`.
- **App log on the Logs page.** Read app.log in NeXroll, with error traces kept with their entry, and download it. Click any event for its details.
- **Add trailer** on Your Trailers. Pick the movie from Radarr's upcoming list and paste a YouTube link or give a file path. A preview shows which video will download.

### Changed

- **The Logs page shows what went wrong.** Scheduler and background warnings and errors appear under Events, not only in app.log, and a message that repeats is recorded once an hour with a count. Request logging keeps changes, failures and slow requests, not every page load.
- **Categories page.** Your categories and the system ones are listed separately, each showing its preroll count, length and schedules. A schedule pointing at an empty category is flagged. **Select** is back for deleting several at once.
- **The category editor fits on one screen.** **Save & Apply to Server** is gone: a running schedule replaced it within a minute. **Apply to server now** stays in the category menu for passive mode.

### Fixed

- **Random rotation stalled on Plex** while music played or a long movie was under way. It now waits only for video that started in the last 20 minutes. Jellyfin and Emby random categories no longer share one rotation, and rotation remembers its place through changes and restarts.
- **app.log never rotated on Windows,** and web-server access lines filled most of it.
- **Installs without Plex logged "Failed to reapply prerolls to Plex"** every five minutes.
- **System categories could be edited** from the Categories grid.
- **Trailers added by hand weren't linked to Radarr,** so a sync downloaded a second one, they stayed after the movie arrived, and they had no poster.
- **"Needs category" counted Library Trailers,** which never have a category, while the Uncategorized filter showed nothing.
- **Today's run on Schedules** led with schedules that had no upcoming window.
- **NeX-Up pages on phones:** Your Trailers scrolled sideways and filters were cut off. Search boxes there and in the sidebar drew a second box inside the first.

## [2.2.2] - 10-02-2026

> Else if chains so only the first matching block plays, NeX-Up trailers that match the film's genre, a prerolls-only setup for Plex's new Apple TV and iOS app, categories you can create where you need them, and fixes for deleted prerolls, category counts and the Upcoming list.

### Upgrading

- **NeX-Up trailers learn their genres on the next sync.** Trailers downloaded before 2.2.2 have none until then, so they don't match a genre yet. No plugin update is needed.

### Added

- **Else if: first match wins.** In Advanced mode, tick **Else if** on a block to check it only when the block above it didn't play. Chain several, for example one genre preroll per movie in your order of priority, and end with a block that has no condition to play when none match.
- **NeX-Up trailers can match the genre of the film starting** on Jellyfin and Emby, like Library trailers. **When no trailer shares its genre** chooses between trailers of any genre and none.
- **Turn off Plex trailers.** The Cinema Trailers card on the Connect page turns off Plex's own trailer sources in one click, so "Play 1 before movie" in Plex's new Apple TV and iOS app plays only your prerolls. That app's "Play Pre-roll Only" option is broken on Plex's side.
- **Create a category on the spot.** Wherever you put prerolls into a category (uploading, editing, Import Folder, the Library's bulk bar, Community downloads), you can create a new one without leaving the page.
- **Remove a server NeXroll can't reach.** A saved Plex, Jellyfin or Emby server that doesn't answer now shows **Can't connect** with a **Remove** button. Before, it could only be disconnected while it was working.

### Fixed

- **Deleted prerolls were never cleaned up.** Deleting more than a quarter of the library on disk looked like an offline share, so the entries stayed and the dashboard said not to remove them. Files deleted from folders that are still there are now removed on the next scan, and when NeXroll can't tell, the dashboard offers to remove them.
- **Refresh Library only reloaded the page.** It now scans the storage folder for added and deleted files, then reloads.
- **Upcoming schedules hid Yearly and Holiday schedules** saved with an earlier year's dates, such as a New Year holiday created last year. They ran on time; the dashboard list now shows them.
- **Categorized prerolls counted as uncategorized.** A preroll whose first category was deleted kept its other categories but showed as uncategorized in the Library's "Needs category", the edit dialog, the schedule editor's preroll picker and sequence duration estimates.
- **Removing a category in the edit dialog didn't stick.** Removing a preroll's first category left it in that category (which still played it), and removing its last category did nothing.
- **Trailers longer than Max Trailer Duration were reported as a YouTube bot block.** They are now reported as skipped for length, and the setting no longer shows "3 minutes" when set to No limit.
- **The holiday country list was in code order.** It is now alphabetical.

### Issues resolved

- [#41](https://github.com/JFLXCLOUD/NeXroll/issues/41): Prerolls didn't play in Plex's new Apple TV app. Plex's "Play Pre-roll Only" is broken there; use **Turn off Plex trailers** with "Play 1 before movie".
- [#43](https://github.com/JFLXCLOUD/NeXroll/issues/43): NeX-Up trailers can now match the playing movie's genre.
- [#44](https://github.com/JFLXCLOUD/NeXroll/issues/44): One genre preroll per movie with a default for the rest, using Else if chains.
- [#45](https://github.com/JFLXCLOUD/NeXroll/issues/45): "Needs category" counted categorized prerolls. Fixed, along with the other places that showed them as uncategorized.

## [2.2.1] - 09-27-2026

> A security update for the YouTube PO-token provider, Plex path mappings that check and set themselves up, per-server prerolls, and fixes for Jellyfin and Emby sequences, sequence sharing and backups.

### Upgrading

- **Windows:** after updating, open NeX-Up and click **Update** on the YouTube downloads card. The old PO-token provider is no longer started (see Security). Docker images already include the fixed one.
- **Jellyfin and Emby:** update the NeXroll Intros plugin (Jellyfin 10.11 1.14.1.0, Jellyfin 12 1.15.1.0, Emby 1.14.1.0). A plugin installed from the NeXroll repository updates itself; the Emby DLL is replaced by hand from the Connect page. Until then, set Max Intros to 0 on Jellyfin so sequences play in full.

### Security

- **The YouTube PO-token provider could be reached from the whole network.** NeXroll ran bgutil 1.3.1, which listened on every network interface and had a remote code execution flaw reachable that way (GHSA-qpv9-8xfj-xx9m). It now runs 2.0.0, which answers only this machine.
- **The Docker image reported fixable vulnerabilities.** They came from the PO-token provider's build tools and outdated dependencies, and from the copies of setuptools and msgpack bundled inside pip. The image now ships only what the provider runs, on patched versions, and no pip.

### Added

- **Can Plex open your prerolls?** Settings > Path Mappings asks your Plex server whether it can open each preroll it is set to play, and says why not when it can't. Plex only: Jellyfin and Emby never need a mapping.
- **Find it for me.** Searches the folders your Plex server can see for every folder NeXroll hands Plex files from (your prerolls, NeX-Up trailers stored outside the preroll folder, and the movie folders Library Trailers read trailer files from), confirms each by finding your files there, and adds the mappings in one click.
- **Browse Plex.** Pick a mapping's Plex folder from Plex's own view of its disk instead of typing it.
- **Test Translation checks with Plex** as well as showing the translated path.
- **The first-run wizard sets up the mapping too.** Its Paths step now appears whenever Plex is connected, not only on Docker, and is skipped when only Jellyfin or Emby is connected.
- **Different prerolls on each media server.** A new **Media server** condition (Advanced mode) plays a block only on the servers you choose, with its Otherwise everywhere else, so Plex and Jellyfin or Emby can each have their own category in one sequence.

### Fixed

- **On Jellyfin and Emby, Max Intros cut sequences short.** The setting that made a random category play one preroll also stopped every sequence after its first block, and on Emby it did so out of the box. NeXroll now decides how many play, as it does for Plex: one preroll from a random category (or the number set on the Connect page), working through the whole category before repeating, while sequences and in-order categories play in full. If you left Max Intros at 0 on Jellyfin and heard a whole random category before each movie, you now hear one.
- **Prerolls Plex could not open were applied anyway.** A path that matched no mapping went to Plex unchanged and nothing played, with no warning. NeXroll now checks each file with Plex before applying and leaves out what Plex can't see; if it can see none of them, Plex keeps its current prerolls. `NEXROLL_PLEX_PATH_CHECK=0` turns the check off.
- **Applying a saved sequence skipped Plex on most installs while reporting success.**
- **The External API's category apply reported success even when Plex refused the change.**
- **A mapping for `/data/pre` also caught `/data/prerolls2`.** Mappings now match whole folder names.
- **Importing a sequence into Saved Sequences never saved it.** It now saves; a sequence whose categories or prerolls aren't on this server opens in the builder to finish instead.
- **Exports left part of the sequence behind.** A fixed block with several prerolls exported only the first, and a full bundle left out the videos of in-order categories and of conditional blocks' alternatives.
- **Full bundles came back under different names.** Apostrophes and other marks were stripped from bundled names, so the imported sequence pointed at categories and prerolls that didn't exist. .m4v and .webm videos were never imported, and a sequence named with a character such as an em dash couldn't be bundled at all.
- **Backups left out your media server logins.** The Plex token and Jellyfin and Emby API keys were in neither backup. Both backups now carry them, and a restore puts them back.
- **A System Backup could miss your latest changes.** Its database copy left out the last few minutes of edits. It now takes a consistent copy.
- **Restoring a Database Backup could hide a schedule conflict.** Ignored conflicts pointed at different schedules after the restore. They now follow their schedules, and sidebar favorites are backed up too.
- **A System Restore on another machine kept the old machine's folders.** New NeX-Up downloads went to a folder that only existed there, and uploaded Generator logos, soundtracks and backdrops were not found. The restore now uses this install's folders and relinks those files, and no longer needs the whole backup to fit in memory.
- **The Path Mappings header showed invented numbers.** It now shows how many prerolls Plex can open and what Plex runs on.
- **Choosing a theme in Settings pushed its name to the edge of the button.**
- **Path Mappings was cramped on phones.**

## [2.2.0] - 09-25-2026

> The stable release of the 2.1 and 2.2 betas. A sequence can now react to the
> film that is starting and be drawn as a flow, NeXroll keeps trailers for the
> movies you already own, one install drives Plex, Jellyfin and Emby together,
> and schedules, backups and system health report what is really happening.
> Coming from 2.0.5, everything on this page is new to you.

**NeXroll 2.2.0** promotes 2.1.0-beta.1 through 2.1.0-beta.3 and 2.2.0-beta.1 through 2.2.0-beta.11, plus the work finished after beta.11 listed further down. The individual beta notes are in CHANGELOG-ARCHIVE.md. Upgrading from 2.0.x or any 2.2.0 beta keeps your library, schedules, sequences, settings and dashboard layout: new settings and tables migrate on first start, and older schedules are repaired without changing what they play. Take a backup before updating all the same.

### Highlights

- **Sequences that react to what is starting.** Turn on Advanced mode and any block can play when a rule holds, or unless it does, with an Otherwise for when it does not: trailers available, time of day, genre, movie or episode, and on Jellyfin and Emby the stored audio format. Flow view draws the same sequence as a node canvas, and Preview shows what each viewer will get, including as Plex or as a chosen genre.
- **Library Trailers.** Trailers for the movies you already own, from the files beside them or downloaded from the link Radarr holds, chosen by hand or by filters. A Library trailers block can match the genre of the film starting, trailer blocks can restrict age ratings, and the pool can keep minimum rating and genre targets.
- **Plex, Jellyfin and Emby at the same time.** Connect every server you run and one set of schedules drives them all. Jellyfin 12 has its own plugin build (1.15.0.0) alongside 1.14.0.0 for Jellyfin 10.11, both with update catalogs, and NeXroll serves the Emby plugin itself.
- **NeX-Up Generator Studio.** One workspace for animated prerolls, with Custom Message and QR Code templates, nine bundled typefaces plus your own, custom video backdrops and soundtrack-length matching. Coming Soon lists gain theme palettes, animated backdrops and an optional QR code, and both generators can be driven from the External API.
- **Eight themes and a redesigned dashboard.** Midnight, Daylight, Cinema, Nocturne, Parchment, Terminal, Neon and Carbon, across a rebuilt dashboard and one consistent layout on every page. Star any page to keep it in the sidebar; favorites follow your account.
- **Schedules that say what they will do.** Holidays land on their real next date, Yearly schedules no longer show "Not scheduled", every schedule type works out its next run from the same rules playback uses, and the calendar shows monthly schedules, filler and conflicts where they actually fall. Conflicts are counted once, from the list the Conflicts page opens.
- **Backups that restore.** Backups now carry your settings, connections and generator output, and a restore no longer drops your NeX-Up, filler and active category choices.
- **A library that is harder to lose.** Deleting a preroll's file moves it to a 30-day trash, a removed preroll stays removed after the next scan, and the Library sorts by date added, name or duration.
- **System health that checks.** The dashboard contacts every configured media server, says which one is down and why, and recovers on its own when it comes back.
- **Community Prerolls.** Multi-select and bulk download, a filter for AI-generated content, and AI badges carried through into your Library.

### Upgrading from 2.0.x

- **Genre-based preroll mapping is gone.** Its settings were removed from the interface in 1.9.10 and the code left running behind them has now been removed too. On Jellyfin and Emby, a genre rule in an Advanced sequence can do the same job.
- **Your dark or light preference carries over** as the Midnight or Daylight theme.
- **Jellyfin 12 needs the 1.15.0.0 plugin**; Jellyfin 10.11 stays on 1.14.0.0. A plugin installed by hand needs a one-time switch to the plugin repository to receive updates, described on the Jellyfin wiki page. The Connect page shows the right repository address for your server.
- **Emby plays prerolls only through the NeXroll Intros plugin**, which the Connect page can now download for you.
- **Check your timezone in Settings after the first start.** Some installs held two settings rows, which made time-of-day schedules run on UTC. The duplicate is merged on startup.

### Issues resolved

- [#36](https://github.com/JFLXCLOUD/NeXroll/issues/36): Jellyfin 12 reported a valid API key as lacking permission, and a generated preroll in a sequence never played on Jellyfin. Both fixed.
- [#38](https://github.com/JFLXCLOUD/NeXroll/issues/38): NeX-Up trailer downloads failed with HTTP 403. The installer and Docker image ship a current yt-dlp.
- [#39](https://github.com/JFLXCLOUD/NeXroll/issues/39): Trailers from the automatic sync stayed pending and never rotated. Fixed, and existing records are repaired on first start.
- [#40](https://github.com/JFLXCLOUD/NeXroll/issues/40): Yearly schedules showed "Not scheduled". Fixed, and existing Yearly schedules are normalized on upgrade.

### Added since beta.11

- **Trailer blocks can restrict age ratings.** Choose which movie or TV ratings a NeX-Up trailers or Library trailers block may play, including in an Otherwise. A restriction with no ratings selected plays no trailers, and trailers with no rating play only when you select Unrated. Existing sequences keep their current selection until you edit them. Ratings describe the film or show, not a separate rating of its trailer.
- **Availability conditions can check the right trailer pool.** Choose Upcoming, Library, or This / next trailer block. The last follows that block's own filters, count and conditions, so a Coming Soon or Now Available intro only runs when matching trailers will follow it. Existing availability conditions keep checking upcoming trailers.
- **Library Trailers can keep minimum rating and genre targets.** Ask for a mix such as two G or PG trailers and five horror trailers, within your existing download and storage limits. Trailers already beside your movies count, one trailer can satisfy two targets, and each sync reports any target it could not meet and why. A replacement only removes a trailer once its successor has downloaded. Configurations without targets behave exactly as before.
- **Sequence blocks can match the stored audio format on Jellyfin and Emby.** An Advanced condition checks the default audio track, or any audio track, of the file about to play, so a Dolby or DTS demo can run in front of films that carry it. Missing or ambiguous metadata plays the Otherwise, as does Plex, which never says what it is about to play. This reads the file's metadata: it cannot see the track a client picks or what a transcode outputs, and it does not distinguish Atmos, DTS:X or THX. Preview can simulate a format.
- **A Library Trailers dashboard card.** Local and downloaded counts, download storage, errors and live sync status, with a Sync button that uses your saved configuration. It is in the dashboard presets, and an existing custom layout gains it without being reset.
- **Favorite pages in the sidebar.** Star the page you are on to add or remove a shortcut. Favorites belong to your account and follow you to other browsers and devices; with sign-in disabled, everyone shares one list. They work in the collapsed sidebar and on phones.

### Fixed since beta.11

- **Yearly schedules showed "Not scheduled" even with a valid seasonal range.** Yearly schedules store a placeholder year, and the next-run calculation moved the start into the future while still comparing it with the stored end year, so a perfectly good season read as expired. Yearly now uses the same recurring window as playback, including ranges across New Year, leap days and optional daily hours, and the editor uses month and day controls with an explicit All year option. Existing Yearly schedules are normalized on upgrade without changing their content, boundary times, priority, enabled state or history, and linked holidays keep their first year.
- **Daily, Weekly and Monthly could disagree with themselves about when they next run.** The next run now comes from the playback rules, respecting every saved filter and first and last date, and paused or lower-priority schedules are kept up to date too. The calendar and filler gaps place an overnight window on both of the days it touches.
- **Editing an older schedule could change its meaning.** Monthly edits keep their real start and end dates and read missing filters as all months or days. Monthly and Holiday daily hours are shown and saved. Fixed-date holidays from earlier releases stay editable, and linked holidays keep their future dates through edits and refreshes. On upgrade, schedules keep their identity, content, priority, enabled state and history while their next-run dates are refreshed.
- **Malformed saved timing could crash a schedule or quietly run it all day.** A schedule with timing NeXroll cannot read now says it needs repair. It can still be paused, but not re-enabled until the timing is fixed, and the wizard catches incomplete choices before moving on.
- **System health stayed green after a media server went offline.** Health trusted saved settings rather than asking the server. It now makes an authenticated request to each configured Plex, Jellyfin and Emby server, refreshes every 30 seconds, shows Unhealthy with the reason, and clears itself when the server returns. A plugin registration with no server address to test shows as unverified.
- **A sequence restricted down to nothing could let unrelated prerolls play.** When a rating or audio rule leaves nothing to play, the Plex list is now cleared and Jellyfin and Emby no longer fall back to the active category. Older trailers pick up their ratings on the next normal Radarr or Sonarr sync, without being downloaded again.
- **Dashboard conflict counts did not take you to the conflicts.** Counts, health messages and calendar conflict badges now open Schedules > Conflicts directly, from the keyboard too.
- **The Library Trailers card flashed while the dashboard updated.** The card was being rebuilt on every dashboard change, throwing away its data. It now keeps its state and refreshes in the background.
- **The Community AI badge disappeared once a preroll was in your Library.** Prerolls downloaded from the Community `/AI/` directory now show the badge in grid and list views, the preview panel and the edit dialog, including ones downloaded before this release, and keep it through renames and category changes.
- **The Emby plugin NeXroll handed out was an old build.** Since beta.10 the Connect page, the Docker image and the installer served NeXroll Intros 1.0.0.0, a March build that predates the fix for intros failing to cache on Linux servers without a home directory, such as linuxserver.io containers. They now serve 1.14.0.0, built from the current plugin source. If you installed the Emby plugin from NeXroll, download it again from the Connect page and restart Emby.
- **The sequence canvas scrolled out of view while you edited a long block.** On desktop the List and Flow panel now stays on screen beside the settings. Smaller screens keep the normal stacked layout.
- **The sequence editor had no way out except saving it.** Opening a saved sequence from Schedules > Library put you in the builder with Save as the only exit. Leaving through the sidebar looked like it abandoned the edit, but nothing cleared it: the changed blocks stayed in memory, still pointing at the original sequence, so reopening the builder resumed an edit you thought you had dropped and the next save wrote it over the version in your library. Cancel now sits beside Import and Preview, clears the editor and returns you to the library, asking first when there is unsaved work. Moving a block on the Flow canvas counts as unsaved work, because that layout is saved with the sequence.
- **The community match suggestions were unreadable.** Picking a match by hand showed a list whose rows were wider than the panel holding them, so every title was clipped and the list scrolled sideways. The community ID is a long web address with no spaces in it, and nothing told the row it was allowed to shrink. Titles and IDs now fit the panel and give you the full value on hover.
- **Library Trailers contradicted itself about replacing trailers.** The note under the filters said trailers you already have are never deleted and in the same breath that they are the first replaced, without saying that only downloads are ever swapped out, and only when a download limit is full. With downloads switched off it now says plainly that nothing is ever swapped out, and otherwise that trailers sitting next to your movies are never removed.
- **A trailer block built in an earlier release kept its old name.** The sequence builder named a block from a label saved with it rather than from what the block is, so a sequence built before NeX-Up trailers was renamed still read "Upcoming trailers" while a new one read "NeX-Up trailers". Only the name differed; both played the same. Blocks are now named by what they are.
- **Downloaded library trailers filled up the preroll library.** The grid already holds back downloaded trailers, but it recognised them by a path under the NeX-Up storage folder in `movies/` or `tv/`, and Library Trailers download to `library/`. Unlike Coming Soon trailers they have no category of their own either, so the path was the only thing identifying them, which left them the one kind of downloaded trailer still listed by default. They now sit behind the same show-hidden control as the rest, and are counted in the library header alongside them.

## [2.0.5] - 07-28-2026

### Fixed

- **Overnight schedules (e.g. Friday 10 PM - 3 AM) could be attributed to the wrong day**, dropping out of their window right at midnight or activating a day early. Schedule-active checks now anchor to the occurrence's actual starting day for every recurrence type, not just yearly.
- **"Next run" could be wrong, or the app could error, for monthly schedules on days 29-31 and for yearly/holiday schedules landing on Feb 29.** The next-run calculation now searches forward using the real recurrence pattern (or the Holiday API for holiday-linked schedules) and skips invalid dates instead of assuming every month has the stored day.
- **A schedule made of only a sequence (no category) was wrongly logged as broken and never applied.** Sequence-only schedules are now recognized as valid.
- **Sequential-type blocks in a sequence were silently skipped everywhere** (schedule apply, filler apply, manual "Apply to Server", and the dashboard's current-intro resolution) - only "random" blocks ever resolved to a preroll. Sequential blocks now resolve correctly, in stable ascending order.
- **The scheduler's background verification loop used the host/container clock instead of your configured Settings > Timezone**, which could falsely flag disabled prerolls as "expected" in a permanent mismatch loop, and always assumed non-playlist mode - silently flipping a playlist-mode category back to random roughly every 5 minutes. All three are fixed; verification now respects your timezone and the category's actual playlist setting.
- Fixed a race condition where an API-triggered schedule check and the background scheduler loop could evaluate schedules at the same time and step on each other.
- Fixed a crash and stale dashboard state that could occur when a schedule transitioned to "no active schedule" or left a filler category.
- Holiday-linked schedule dates now refresh daily from the Holiday API instead of only resolving at evaluation time, and random-mode NeX-Up trailer blocks now rotate the same way random category blocks do.
- **Restoring a backup could silently break the links between schedules/sequences and the prerolls they reference**, since SQLite reassigns row IDs on restore. Backups now export preroll/sequence IDs and remap every reference on restore so schedules and fixed-sequence blocks keep pointing at the right prerolls (backup schema bumped to v3).
- **Deleting a preroll could leave dangling references** in saved sequences and schedule sequence blocks (previously only the schedule's direct preroll list was cleaned up). The delete path also no longer uses a raw `PRAGMA foreign_keys=OFF` query, closing a narrow window where a crash mid-delete could corrupt references.
- **Uploading a file as a "replace duplicate" deleted and recreated the preroll row**, breaking any schedule or sequence that referenced the old ID. Replacing a duplicate now updates the existing row in place instead.
- Preroll uploads, renames, and category moves are now race-safe under concurrent requests and roll back cleanly if a file operation fails partway through; renaming to a filename that already exists now returns a conflict instead of silently overwriting it; Windows-reserved/invalid filenames are rejected; case-only renames (e.g. `Movie.mp4` to `movie.mp4`) now work correctly.
- File hashes are now always recomputed on the server during upload, closing a duplicate-detection bypass where a client could supply a fake hash.
- Dashboard active/upcoming/inactive schedule counts and the `/scheduler/debug` view now use the same evaluation logic as the scheduler itself - previously they could miscount yearly, holiday, and recurring schedules.
- **The Conflict Detection Wizard could miss real conflicts and offer bad "quick fixes"**: it didn't always account for a lower-priority exclusive schedule still winning, its one-click blend fix could enable blending on only one side of a pair (which doesn't actually blend anything), and its priority-bump suggestion could push a schedule's priority above the max of 10. The wizard's logic has been rewritten to match the backend's conflict evaluation exactly.
- Escape key, focus handling, and background scroll-lock are now consistent across all dialogs (block editor, pattern import/export, sequence preview, and the ~18 modals in the main app), with a defined stacking order when more than one is open.
- Fixed a race in the Holiday Browser where rapidly switching country or year could display stale results from an earlier, slower request.

### Changed

- Editing a saved sequence now propagates to any schedule built from it and re-triggers the scheduler immediately, instead of leaving the schedule stale until its next natural evaluation.
- Schedule create/update validation is stricter: type and priority (1-10) are checked, a start date is required, end dates must fall after start dates (except for yearly/holiday schedules), and referenced categories/sequences must actually exist.

## [2.0.4] - 07-04-2026

### Fixed

- **Independence Day (and other fixed-date holidays) could show/schedule on the
  wrong day.** The Holiday Browser and holiday-linked schedules pull dates from
  an external calendar API, which reports the government's "observed" date
  instead of the real one when a fixed holiday falls on a weekend (e.g.
  Independence Day 2026 falls on a Saturday, so the API reports July 3rd with
  no way to recover the real July 4th). Known fixed-calendar holidays
  (Independence Day, Christmas, New Year's Day, Juneteenth, Veterans Day, and a
  few others for US/CA) are now corrected back to their true date, and now
  correctly show "Fixed date" instead of "Variable date."
- **A brief outage in the external Holiday API could permanently blank out
  holiday data for the rest of the app's uptime.** Holiday lookups were cached
  forever with no expiry, so a single failed request (e.g. right after
  container start, before networking is ready) locked in an empty/fallback
  result until the next restart - affecting the Holiday Browser, the
  scheduler's per-tick holiday resolution, and both the automatic and manual
  "Refresh Holiday Dates" paths. Holiday data now refreshes every 24 hours and,
  if a refresh fails, keeps serving the last known-good data instead.
- **A holiday schedule could resolve to the wrong holiday if its name was a
  substring of another** (e.g. "Christmas" silently matching "Christmas Eve"
  instead of "Christmas Day", depending on API list order). Matching now tries
  an exact name match first, only falling back to substring matching as a last
  resort.
- **Manually clicking "Refresh Holiday Dates" could roll back a schedule
  you'd deliberately pre-configured for next year's holiday** back to the
  current year's date - the automatic startup refresh already skipped
  future-dated schedules, but the manual button didn't. Both now share one
  implementation.
- Removed a dead, broken "create schedule from holiday" API path that never
  linked the schedule for yearly auto-updates and used a field name the
  frontend didn't actually send.
- **Manually-applied sequences (the Apply button, including ones that mix in
  NeX-Up trailers) never reached Jellyfin or Emby.** Applying a sequence wrote
  the resolved paths straight into Plex's preroll field, but for Jellyfin/Emby
  it only recorded that the apply "succeeded" without storing which sequence
  was applied anywhere the plugin could read — so the plugin's per-playback
  `/plugin/intros` request fell through to whatever category/schedule was
  already active, silently dropping the sequence (and any NeX-Up trailers in
  it). The plugin resolver now honors the manually-applied sequence for the
  same 15-minute window Plex respects.
- **Diagnostics bundles were missing scheduler activity and plugin/NeX-Up
  events.** The scheduler wrote its log lines to a different fallback
  directory than the rest of the app on Linux/Docker, so bundled `app.log`
  silently excluded every `SCHEDULER:` line; a bundle now also includes
  `logs/events.log`, dumped from the database-backed event log (plugin
  requests, scheduler decisions, NeX-Up activity) that the file log never
  captured to begin with.
- **Calendar text could become unreadable in dark mode** when a schedule's
  color was white, yellow, or another light color — every schedule chip and
  bar across the day/week/month calendar views (and the dashboard's "This
  Week" tile) hardcoded white text on top of the schedule's own color.
  Text color is now chosen for contrast against each schedule's actual color.

## [2.0.3] - 07-04-2026

### Fixed

- **Schedules could silently stop activating, with the dashboard's "Last Applied"
  time, "Currently Running", and "Currently Showing" all going stale.** The
  scheduler determined "is it time for this schedule to run" using the
  container/OS clock's own notion of local time instead of the app's configured
  Settings > Timezone — so if the two ever diverged (for example a container
  whose `TZ` is set but not actually honored by its base image), the scheduler
  could evaluate schedules against the wrong hour and even the wrong day, while
  the Calendar view (rendered in the browser) kept showing the correct day. All
  schedule-activity checks, `last_run`/`next_run`, and the manual "apply
  sequence/category" protection window now consistently derive "now" from
  Settings > Timezone instead of the ambient system clock.
- **Dashboard showed prerolls as "Uncategorized" even after tagging them with a
  category.** The Prerolls tile's "Uncategorized" count and "X of Y categories
  used" stat only checked a preroll's legacy single-category field, not the
  multi-category assignments used since v1.13.0 — so prerolls categorized only
  through the multi-category picker were counted as uncategorized on the
  dashboard even though Library > All Prerolls > Uncategorized correctly showed
  them as categorized. The dashboard tile now checks both.

## [2.0.2] - 07-01-2026

### Fixed

- **Thumbnails now work with a custom preroll folder outside the data directory.**
  When the Preroll Folder pointed at a path that isn't under NeXroll's data
  directory (common in Docker when aiming it at an existing library), thumbnail
  URLs resolved to a relative `..` path that the browser collapsed into an
  unmapped location — so every preroll showed a blank thumbnail even though the
  images existed on disk, and re-initializing didn't help. Thumbnails are now
  served through a resolver that works no matter where the preroll folder lives.
- **Log timestamps show in your local time.** The Logs page displayed timestamps
  shifted by your UTC offset (a few hours ahead, sometimes the wrong day) because
  the stored UTC time wasn't marked as UTC. Timestamps are now labeled UTC and
  rendered in the viewer's local timezone.

## [2.0.1] - 06-30-2026

### Fixed

- **Holiday-linked schedules no longer flip on and off when the Holiday API is
  briefly unavailable.** A holiday/yearly schedule resolved its date live on
  every scheduler tick, and a transient lookup failure made the schedule count
  as inactive for that tick — so the scheduler would fall back to another
  schedule/category and the wrong prerolls would play, alternating between
  correct and incorrect from one playback to the next (on Plex and the
  Jellyfin/Emby plugin alike). The active-check now falls back to the schedule's
  stored date when the live lookup fails, so a flaky API can't toggle it.

## [2.0.0] - 06-29-2026

**NeXroll v2.0.0** — the stable release of the v2 line, a top-to-bottom modernization of the app. Promotes beta.1 through beta.15; their individual notes are in CHANGELOG-ARCHIVE.md. Upgrading from v1.x is safe — your data carries over and the first-run wizard is skipped automatically.

### Highlights

- **All-new "Arr-style" interface** — a collapsible sidebar with built-in search and per-section colors, a redesigned dashboard with quick-action tiles, a first-run onboarding wizard, and deep-linkable (refresh-safe) URLs for every page.
- **Community Prerolls** — search and browse the community library by category, platform, creator, and upload date, with pagination, and one-click downloads.
- **NeX-Up** — trailers for upcoming Radarr/Sonarr releases with **cookie-free YouTube downloads** (a built-in PO-token provider) in a Plex-friendly H.264 format, plus a Coming Soon List generator and release-date-aware retention.
- **Plex, Jellyfin & Emby** — download and remotely configure the Jellyfin/Emby plugin from the Connect page; no shared mount required (the plugin streams and caches).
- **Security & operations** — Require Login now protects the entire API, logs auto-redact API keys/IPs on export, plus a built-in Factory Reset, a Storage Usage view, and Backup/Restore with live progress.

---

The notes for each 2.1.0 and 2.2.0 beta, and for 2.0.0-beta.15 and earlier
back to 1.9.8, are kept in [CHANGELOG-ARCHIVE.md](CHANGELOG-ARCHIVE.md).
