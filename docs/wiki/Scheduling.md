# Scheduling

NeXroll's scheduling system allows you to automatically change which prerolls play based on dates, times, and custom rules.

## Schedule Types

Choose the recurrence separately from whether a schedule is Standard, Exclusive or Blend:

| Type | When it runs |
|---|---|
| **Daily** | Each day within its saved first/last dates and optional daily hours |
| **Weekly** | Selected weekdays within its saved date limits and optional daily hours |
| **Monthly** | Selected months, on days of the month or on a weekday of the month (such as the 2nd Saturday), within saved date limits and optional daily hours |
| **Yearly** | All year, a recurring month/day window, or a weekday of a month (such as the 2nd Sunday of May), with optional daily hours |
| **Holiday** | A linked public holiday occurrence, or the saved fixed dates of an older unlinked holiday schedule |

> **New in 2.2.0:** Next-run calculation, calendar intervals, and playback now use consistent timing rules. The following upgrade behavior includes these fixes.

### Yearly windows

Choose the first and last **month and day**, such as December 1 through December 25. A window can cross New Year, such as December 20 through January 5. The old stored year used to represent these dates does not expire the schedule. Optional daily hours restrict playback inside the seasonal window.

A February 29-only window runs in leap years. A wider season containing February 29 still runs on its valid dates in other years; the missing day does not disable the whole season. Review the next occurrence and calendar after saving. You do not need to delete and recreate an older Yearly schedule to repair its next-run date.

### Runs next

The **Timing** step lists the schedule's next five runs as you change it, worked out with the same rules the scheduler uses, so you can check a rule before saving it. For example, the 2nd Sunday of May shows **Sun, May 9, 2027, all day**, then **Sun, May 14, 2028, all day**. Days in a row show as one run (**Fri, Dec 4 through Sat, Dec 5, 2026**), and overnight hours show where they end (**Fri, Dec 4, 10:00 PM to Sat, Dec 5, 2026, 3:00 AM**). A schedule that is running shows **Now through...**, and one with no gaps and no last date shows **Now, with no end date**.

If the timing isn't finished, the list says what is missing. If the schedule would never run again (for example, a last date that has passed), it says so. Times are in NeXroll's time zone, shown beside the list. The list doesn't consider priority: during an overlap, a higher-priority schedule can still play instead.

### A weekday of the month (Mother's Day, the 2nd Saturday)

Some days move every year but always fall on the same weekday: Mother's Day in the US is the 2nd Sunday of May, Father's Day the 3rd Sunday of June, Memorial Day the last Monday of May. These are not public holidays in most countries, so the **Holiday** list doesn't have them. Set them up with a weekday rule instead:

- **Once a year:** choose **Yearly**, then **Runs every year: A weekday of a month**. Pick which one (1st, 2nd, 3rd, 4th, 5th or Last), the day and the month. Mother's Day is **2nd**, **Sunday**, **May**.
- **Every month:** choose **Monthly**, pick the months, then **Runs on: Weekday of the month**. A movie club on the 2nd Saturday of each month is **2nd**, **Saturday** with all twelve months selected.

You can pick more than one of each. **1st** and **3rd** with **Friday** runs on the 1st and 3rd Friday. **Last** is the final one in the month, however long the month is. A month with no 5th of that weekday is skipped.

The Holiday step links here too: if the day you want isn't listed, **Set it up as Yearly** switches the schedule to this rule.

Daily start and end times work as they do everywhere else. Hours that run past midnight belong to the matching evening: 10 PM to 2 AM on the 2nd Saturday also plays until 2 AM on the Sunday after it.

A weekday rule covers the day itself. For several days around it, such as the whole Mother's Day weekend, use a Yearly date range and move it each year. Picking **2nd** with **Saturday** and **Sunday** doesn't do it: when May 1 is a Sunday, the 2nd Saturday falls six days after Mother's Day.

### Monthly and Holiday timing

Monthly keeps its actual first and last active dates. A day that does not exist in a month is skipped rather than moved to a different day. Older Monthly schedules that omitted month/day filters retain their meaning: an omitted filter means all months or all days, not an automatically selected single date.

Monthly and Holiday expose optional daily start/end hours and retain them through editing. Linked holidays keep their selected future first year as dates refresh; older fixed-date holidays remain editable.

## Standard, Exclusive and Blend

Each schedule has one of three behaviors, chosen in the **Set priority and fallback behavior** step when you create or edit it. They decide what happens when schedules overlap.

| Behavior | When it overlaps other schedules |
|---|---|
| **Standard** (default) | The highest priority wins. Only the winner plays |
| **Exclusive** | Wins over every Standard and Blend schedule |
| **Blend** | Takes turns with the other active Blend schedules |

NeXroll picks the schedule from the date and time, about once a minute, before any movie starts. It never picks a schedule by what is about to play. To play different prerolls for different movies, by genre, by server, or by time of day, use one schedule with a sequence whose blocks have conditions; see [Advanced Sequences](Advanced-Sequences). For one genre preroll per movie, see the recipe [One genre preroll per movie, in priority order](Advanced-Sequences#one-genre-preroll-per-movie-in-priority-order).

### Standard Mode
Overlapping **Standard** schedules are not combined. The one with the highest [priority](#priority) plays, and the others wait until it ends. A tie goes to the schedule that ends first, then to the one that started first.

If the winner's sequence has nothing to play for a movie (for example, every conditional block is skipped), NeXroll does not hand that movie to another schedule. Give the sequence a block that plays when nothing else does, such as the last block of an [Else if chain](Advanced-Sequences#else-if-first-match-wins).

### Exclusive Mode
When a schedule is **Exclusive**, it takes complete control while it is active. Only that schedule's category or sequence plays, whatever else is scheduled. If several Exclusive schedules overlap, the highest priority wins, then the one that ends first.

**Use cases:**
- Holiday-specific prerolls (only Christmas prerolls during December)
- Special events (movie premiere night)
- Time-restricted content (mature content after 10pm)

### Blend Mode
When two or more **Blend** schedules are active, NeXroll mixes them over time. Every 3 minutes it picks one of them at random and plays its category or sequence, so across an evening each one gets turns. A blended sequence always plays whole; NeXroll never interleaves blocks from two sequences.

A Blend schedule whose category has no enabled prerolls is left out of the picks, and the dashboard says so; the others take turns without it.

A schedule that wins with nothing to play (its category has no enabled prerolls, or its sequence finds nothing) plays nothing: Plex gets an empty list and Jellyfin and Emby get no prerolls. A lower-priority schedule does not step in; switch the empty one off if you want it to. Up to 2.4.0, Plex kept playing whatever the previous schedule had given it.

While two or more Blend schedules are active, Standard schedules that overlap them wait. A single active Blend schedule behaves like a Standard one.

**Use cases:**
- Seasonal additions (add fall-themed prerolls to your regular rotation)
- Category mixing (combine multiple holiday categories)

## Creating a Schedule

1. Go to **Schedules** tab
2. Click **Add Schedule**
3. Configure:
   - **Name**: Descriptive name (e.g., "Christmas 2025")
   - **Category**: Which preroll category to use
   - **Date Range**: Start and end dates
   - **Time Range** (optional): Restrict to specific hours
   - **Standard / Exclusive / Blend**: How it behaves when it overlaps other schedules
   - **Priority**: Set priority level (1-10)
   - **Use Sequence**: Optionally use a saved sequence instead of a category
   - **Enabled**: Toggle to activate/deactivate

### Using Sequences in Schedules

Instead of a simple category, you can use a saved sequence:

1. Toggle **Use Sequence** when creating/editing a schedule
2. Select a saved sequence from the dropdown
3. When active, the schedule resolves the sequence into preroll paths

This is great for theater-style experiences (e.g., Coming Soon intro → random trailers).

## Date & Time Ranges

### Date Range
- **Start Date**: When the schedule becomes active
- **End Date**: When the schedule stops (inclusive)
- Leave end date empty for ongoing schedules

### Time Range
- **Start Time**: Hour when schedule activates (24-hour format)
- **End Time**: Hour when schedule deactivates
- Supports overnight ranges (e.g., 10pm-3am = 22:00-03:00)
- **Timezone**: Uses the timezone saved in NeXroll Settings; check this even when Docker's `TZ` is configured

**Example: Adult Swim Style**
- Start Time: 22:00 (10pm)
- End Time: 03:00 (3am)
- This schedule is only active from 10pm to 3am

## Priority

When schedules overlap, priority decides which one plays.

### How Priority Works
- Schedules have a priority level from 1 (lowest) to 10 (highest). New schedules start at 5
- Exclusive schedules win first. Among overlapping Exclusive schedules, or among overlapping Standard schedules, the higher priority wins
- A tie goes to the schedule that ends first, then (for Standard) to the one that started first
- Overlaps NeXroll has to settle by a tie are shown with orange warning badges, so you can set the priorities yourself

### Example Scenario
You have two schedules covering December 25th:
1. "Holiday Season", December 1 to 31, priority 5: general winter prerolls
2. "Christmas Day", December 25, priority 8: Christmas-specific prerolls

On December 25th, "Christmas Day" wins and only its prerolls play. "Holiday Season" plays again from December 26th.

Older NeXroll releases had a separate **Win/Lose** setting. It no longer exists; priority alone decides.

## Fallback and Filler

### Per-Schedule Fallback Category

Each schedule can have a **Fallback Category** that activates when that specific schedule ends.

### Filler Category (Global)

The **Filler Category** fills gaps when **no schedules are active at all**:

1. Configure in **Settings → General → Filler Category**
2. Choose a filler type:
   - **Category** — Use any category as the gap filler
   - **Sequence** — Use a saved sequence
   - **Fixed Preroll** — Play one preroll from your library
   - **Coming Soon List** — Use a generated Coming Soon List video
   - **Dynamic Preroll** — Use a video made in the NeX-Up Generator
3. Toggle to enable/disable

**Priority Order:**
1. Active Schedule → per-schedule fallback → Filler Category → Unchanged

See [Configuration - Filler Category](Configuration#filler-category) for details.

## Schedule Conflict Detection

NeXroll automatically detects potential conflicts:

- **Orange badges** appear when overlapping schedules tie at the same priority
- **Calendar indicators** show conflicts in Day, Week, and Month views
- **Lock icon** on higher-priority schedules, greyed-out on lower-priority ones

## Schedule Organization

Schedules are organized into three sections:
- **Currently Running** — Active right now
- **Enabled Schedules** — Ready but not currently running
- **Disabled Schedules** — Paused/inactive

## Calendar View

The Calendar provides a visual overview of your schedule:

### Color Coding
- **Teal**: Exclusive schedule active
- **Purple**: Blend mode (multiple schedules mixing)
- **Orange**: Conflict detected (overlapping exclusives)
- **Blue**: Today indicator
- **Filler**: Shows filler category events on days with no active schedules

### Views
- **Year**: Full year overview
- **Month**: Detailed monthly view
- **Week**: Day-by-day breakdown

### Weekly Calendar Preview

The Dashboard Overview includes a mini calendar showing this week's scheduled prerolls with a **View Full Calendar** button.

### Hovering/Clicking
- Hover over a day to see active schedules
- Click for detailed breakdown of what's playing

## Best Practices

### 1. Use Exclusive Sparingly
Only use Exclusive mode when you truly want one category to dominate. For most cases, Standard with a sensible priority, or Blend for variety, is enough.

### 2. Set Proper Date Ranges
Don't leave schedules active indefinitely. Set clear end dates, especially for holidays.

### 3. Test with Calendar
Before a schedule goes live, check the Calendar view to ensure it appears when expected.

### 4. Configure Timezone
Set the timezone in **NeXroll Settings**. Docker users can also set `TZ` for the container, but it does not replace checking NeXroll's saved timezone:
```yaml
environment:
  - TZ=America/New_York
```

### 5. Use Priority for Overlaps
When schedules must overlap (e.g., "Holiday Season" spans multiple specific holidays), give the more specific schedule the higher priority.

### 6. Use Filler for Gaps
Configure a Filler Category to ensure something always plays, even when no schedules are active.

## Scheduler Status

The Dashboard shows real-time scheduler status:
- **Active Schedules**: Currently running schedules
- **Next Change**: When the next schedule change occurs
- **Currently Showing**: What category is currently applied to Plex/Jellyfin

## Upgrading existing schedules to 2.2.0

Take a [backup](Backup-and-Restore#before-you-upgrade) before upgrading. Startup migration refreshes compatible recurrence representations and next-run metadata while retaining schedule identity, content, priority, enabled state, and history. It does not require recreating schedules. Imported/restored schedules also receive refreshed next-run dates.

First/last date limits and daily hours remain in force. Overnight occurrences belong to the day they start and appear across both calendar days. Next-run metadata is refreshed for paused and lower-priority schedules too; a computed next occurrence does not enable a paused schedule or make it win a conflict.

Malformed saved timing is retained for repair and reported instead of silently becoming an all-day schedule. You can pause it, correct the timing in the editor, then save and re-enable it. Review any repair warning and the calendar after upgrading.

Saved sequences keep their existing behavior unless you add the new [rating restrictions and availability conditions](Advanced-Sequences#trailers-available). When a new restricted sequence has no matches, NeXroll does not substitute unrelated category prerolls; explicitly configured other blocks and blend partners can still play.

## Troubleshooting

### Schedule Not Activating
1. Check **Enabled** is toggled on
2. Verify date range includes today
3. If using time range, check current time is within range
4. Verify timezone is set correctly

### Wrong Time Activation
- Check the timezone saved in **NeXroll Settings** on either platform
- Check Docker `TZ` or the Windows timezone separately if other timestamps also look wrong
- Check **Settings → Logs** for scheduler activity

### Overlapping Schedules Conflict
- Give the schedule that should win a higher priority
- Consider converting both to Blend mode if they should take turns
- Check Calendar view for conflicts (orange indicators)

### Prerolls Not Updating in Plex
1. Check scheduler status on Dashboard
2. Verify path mappings are correct
3. Test with "Apply to Plex" button manually
4. Check Plex server is reachable
