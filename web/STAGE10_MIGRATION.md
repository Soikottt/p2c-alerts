# Stage 10 migration (SQL)

For a click-by-click guide read `STAGE10_SETUP_GUIDE.md`. This file is the technical version.

**Nothing in this guide was run on your real database. I tested it only on a throw-away test database.** You run it yourself, after a backup.

## What it does
Adds new tables that start with `manager_`, indexes, protection triggers and eight starter request categories. It does not change or delete any old table, column or row (checked by comparing every old table before and after).

## 1. Back up
Neon → your project → **Branches** → **Create branch** (copy of the data). Keep it a few days.

## 2. Preflight (read only)
Run `web/sql/stage10_preflight.sql` in the Neon SQL Editor. Each line must say `OK`. If a line says `PROBLEM`, stop and send me the screenshot. A line starting `NOTE` is fine.

## 3. Apply
Run `web/sql/stage10_apply.sql`. It runs in one transaction and can be run again safely. A rerun does not change categories you edited.

## 4. Verify
Run `web/sql/stage10_verify.sql`. Every line must say `OK`.

## 5. Use
Upload the new `web` folder (see `DEPLOY.md`, "Stage 10").

## Rollback
1. Open `web/sql/stage10_rollback.sql`. Near the top, put `DELETE MANAGER PORTAL DATA` between the quotes of the `confirmation` line.
2. Run it. **This deletes every manager login, request, timeline, attachment, notification and portal audit row.** Without the words it stops and removes nothing.
3. Old tables are not touched. To go back further, use the Neon branch from step 1.
4. Put the previous Stage 9 `web` folder on GitHub again if you also want the old pages.

Note: the weekly backup ZIP of the old app does not include the new tables. Use Neon branches for them.

## Update 1 (3 Dec)
`stage10_apply.sql` now also has "Update 1". If you ran the first version, run the file again: it adds the table `manager_publisher_roles` and the clearer amount wording, and changes nothing else. Then run `stage10_verify.sql` again. Rollback also removes this table.
