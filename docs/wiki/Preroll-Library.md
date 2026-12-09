# Preroll Library

The library is every video NeXroll knows about: prerolls you uploaded, folders you indexed, prerolls downloaded from the community, trailers fetched by NeX-Up, and videos produced by the Generator Studio.

---

## Browsing

Switch between **grid** and **list** with the view toggle in the page header.

- **Grid** shows thumbnails. Hover a card for Preview, Edit and Delete.
- **List** is a sortable table — name, category, duration, community status, date added.

**Refresh Library** in the page header scans your storage folder for files added or deleted outside NeXroll, then reloads the library. It shows **Scanning...** while it runs and reports what it found. (Before 2.2.2 it only reloaded the page, so it seemed to do nothing after you deleted files on disk.)

Use the **Preview panel** toggle to open an inspector on the right. It plays the selected preroll inline (muted, looping) and shows category, duration, resolution and tags. Click a row to inspect it; the **Preview** button always opens the full-size player.

### Filtering

Since 2.2.0, prerolls linked to the Community library's `/AI/` directory show the same **AI-generated** badge in Library grid/list views, the preview panel and the edit modal. Existing downloads with their Community link already receive the badge; no new download is needed. Renaming or moving the local file to another category does not remove it. The label comes from the saved Community source, not an analysis of the video or its filename. Unlinking that source removes the label; files without a Community source are not automatically classified.

The command row filters by category, tag, and free text. Two filters are worth knowing:

- **Show/hide NeX-Up trailers** — trailers can outnumber your actual prerolls, so this hides them without deleting anything.
- **Show/hide generated prerolls** — same idea for Generator Studio output.

---

## Adding prerolls

Open **Library → Add Prerolls**. There are two ways in, and they behave differently.

### Upload

Drag files anywhere onto the page or browse for them. NeXroll copies each file into its own storage, generates a thumbnail, probes duration and resolution, and creates a library entry. Use this when the videos are not already organised on disk.

- Files are added to the list each time you browse or drop, so you can gather them from several folders. Remove one with its **x**. Files that aren't videos are left out, and so are files over 500 MB (index their folder with Import Folder instead).
- The **Details** panel applies to every file in the upload: categories, tags (separated by commas) and a description.
- **Skip files already in the library** (on by default) compares file contents, so a renamed copy of a preroll you already have is caught too. Turn it off to upload a second copy on purpose.
- While uploading, each file shows its progress and the panel shows the whole upload's progress. **Cancel upload** stops the file being sent; a file the server already has is still saved, and the upload stops after it.
- Afterwards each file shows **Added**, **Already in library** or **Failed** with the reason. Failed files stay in the list so you can retry them.

### Index an existing folder

Point NeXroll at a folder you already keep prerolls in. It records the files where they are — **nothing is copied or moved**. Subfolders become categories.

This is the right choice when your prerolls live on a NAS or a share you manage yourself. It is also the one that needs a path your media server can open: see [Path Mappings](Path-Mappings).

> Files indexed in place are never deleted by NeXroll's trash. Removing such an entry removes the database row only.

---

## Categories

Open **Library → Categories**.

Categories are how schedules select content: a schedule points at a category, not at individual files. A preroll can belong to several categories at once, and they are all equal. A preroll can also have no category; the Library's **Uncategorized** filter finds those.

NeXroll stores an uploaded file in a folder named after the first category you choose for it. The folder only decides where the file sits on disk; which schedules play it depends on its categories alone. Removing or deleting that first category doesn't delete or strand the file.

You don't have to come here first to make a category. Wherever you put prerolls into one, you can create it on the spot:

- **Uploading, or editing a preroll:** open the **Categories** box and click **New category**, or type a name that doesn't exist yet and press Enter. (When the name you type partly matches a category, Enter picks that category; use **Create** in the list to make the new one.)
- **Import Folder, the Library's bulk bar, and Community Prerolls downloads:** choose **+ New category…** at the bottom of the category list, type the name, and click **Create**.

The new category is selected straight away. Typing the name of a category you already have selects that one instead of making a duplicate.

Each category has:

- **Name and description**
- **Plex mode** — how the category is applied when a schedule uses it: **shuffle** (the server picks at random from the set) or **playlist** (the server plays them in order).
- **Apply to Plex** — whether this category is pushed to the server at all.

Categories created by NeXroll itself — *NeX-Up Movie Trailers*, *NeX-Up TV Trailers*, *NeX-Up Prerolls*, *Coming Soon Lists* — are marked as system categories. You can schedule them like any other, but NeXroll manages their membership.

### The Categories page

The page lists **Your categories** first, then **System categories**, as a grid or a list (the toggle beside the search). Each category shows how many prerolls it holds, how long they run together, and how many enabled schedules use it. A category a schedule uses but that holds nothing is flagged, for example **1 schedule, empty**, because that schedule has nothing to play. The sort menu (or the list's column headings) orders both views.

- **Click one of your categories** to edit it. The name and description sit at the top, the category's prerolls on the left and a picker for adding more on the right. Adding and removing prerolls saves straight away; **Save** keeps a changed name or description.
- **Click a system category** to see its prerolls in the Library. System categories can't be edited or deleted.
- **The ⋮ menu** has **View in Library**, **Apply to server now**, and for your own categories **Edit** and **Delete**. **Apply to server now** sends the category to your media server immediately, but a running schedule puts its own category back on its next check, within a minute. It is mainly useful in passive mode, or when no schedule, fallback or filler is set up.
- **Select** lets you pick several of your categories and delete them together.

New in 2.2.3: the editor's **Save & Apply to Server** button is gone, for the reason above. System categories no longer open in the editor from the grid view.

---

## Video scaling

Open **Library → Video Scaling**.

Large source files (4K masters, high-bitrate exports) can make a server transcode a preroll that should have played instantly. This page lists every preroll by resolution and flags the oversized ones.

Select the ones you want and create streaming-friendly versions. The original is kept; the scaled copy is added alongside it so you can compare before removing anything.

---

## Sound Correction

Open **Library → Sound Correction**.

Prerolls come from many places, so one can be much louder than the next: a studio logo mastered loud, a fan-made intro recorded quiet. This page shows how loud each preroll is and can level them all to the same loudness, so none jumps out before the movie.

The first time you open the page, NeXroll measures every preroll in the background (a few seconds each). Each one is then shown against the **Target loudness**:

- **Too loud** or **Too quiet**: more than 1 LU away from the target.
- **On target**: within 1 LU.
- **No sound**: the file has a silent soundtrack, so there is nothing to level.

Loudness is measured in LUFS, the scale streaming services and broadcasters use. **-24 LUFS** is the default and suits most libraries: it is the US TV loudness standard and within the range most movies play at, while many prerolls found online are mastered near -14. Choose a louder or quieter target from the list if your movies play noticeably louder or quieter than your prerolls after leveling.

### Leveling

Tick prerolls (or use **Select all**, or **Select all off target**) and click **Level selected**, or use **Level** on a single row. The preroll's edit dialog has the same buttons in its **Sound Correction** box.

- Only the sound changes. The picture is copied as it is; the soundtrack is re-encoded at the same or a higher bitrate.
- NeXroll keeps the original file in a hidden `.nexroll-originals` folder inside your preroll folder, so leveling takes as much extra disk space as the prerolls you level. **Restore original** puts the original back byte for byte.
- A quiet preroll is turned up only as far as its peaks allow (true peak at or below -2 dBTP), so a few stay a little under the target. The page says so on their row.
- If a movie is playing its prerolls, the file is swapped once they have finished.
- Changing the target doesn't touch prerolls you already leveled. **Level** levels them again from the original, so the sound is never processed twice.

Plex, Jellyfin and Emby play the leveled file from the same path; there is nothing to change on the server.

### What isn't leveled

- NeX-Up trailers and the videos NeXroll makes (Coming Soon lists and other generated prerolls) aren't listed.
- Prerolls in a folder you indexed in place are listed but never changed, because NeXroll doesn't change files outside its own preroll folder.
- Only MP4, M4V, MOV, MKV and TS files can be leveled. Other formats (AVI, WMV and so on) are measured but not changed.
- Measuring and leveling need ffmpeg. The page says so if it isn't installed.

### Keeping track of the originals

- Removing a leveled preroll moves its kept original to the Trash as "*name* (original sound)", where you can restore it for the usual time.
- If something outside NeXroll replaces a leveled file, NeXroll measures the new file and moves the old original to the Trash too, since restoring it would undo that change.
- **Refresh Library** never imports the `.nexroll-originals` folder, and uploading the original file again is still recognized as a duplicate.

---

## Trash

Open **Library → Trash**.

Deleting a preroll moves it here rather than removing it immediately. From the trash you can:

- **Restore** — put the file and its database entry back.
- **Delete permanently** — remove the file from disk. This cannot be undone.

Only files NeXroll manages are placed in the trash. Entries for folders you indexed in place are removed from the database without touching your files.

---

## Bulk actions

Select several prerolls with their checkboxes to get a bulk bar:

- Assign a category to all of them
- Delete them together
- Clear the selection

---

## Troubleshooting

**A preroll shows a broken thumbnail.**
Run **Rebuild thumbnails** from the dashboard's Quick actions tile.

**Entries exist but the files are gone.**
Click **Refresh Library**. When you delete prerolls from a folder that is still there, NeXroll removes their entries on the next scan, however many you deleted.

When the missing files were in folders that are now gone or empty, NeXroll can't tell a deletion from a network share or drive that is offline, so it keeps a large batch of them. The dashboard then says so and offers **I deleted them, remove entries**. Click it if you deleted them; otherwise leave them, and they relink when the storage is back. **Remove Missing Rows** under **Settings → Backup & Restore** does the same at any time.

Before 2.2.2, deleting more than about a quarter of the library at once was always treated as storage going offline, and the entries were kept until you used Remove Missing Rows.

**Everything plays except prerolls in one folder.**
Almost always a path your media server cannot open. See [Path Mappings](Path-Mappings).

---

## See also

- [Scheduling Guide](Scheduling) — putting categories on a schedule
- [Sequences](Sequences) — ordering prerolls precisely
- [Community Prerolls](Community-Prerolls) — downloading from the community library
- [NeX-Up](NeX-Up) — automatic trailers
