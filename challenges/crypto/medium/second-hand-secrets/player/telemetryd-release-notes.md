# telemetryd release notes

# 2026-07-06 - 2.0.0

In this release, we are happy to introduce our new protocol to export metric safely and
efficiently. For that we introduced a new API on port 7000, that lets any consumer read encrypted
traffic from the queue in a at-least-once ordered queue.

## Features

- **api:** Added CSV export for gateway inventories, with quoted site names when needed. (Issue #1602)
- **dashboard:** Added per-region queue dashboards. (PR #1804)
- **docs:** Added a quick-start checklist for field technicians. (Issue #1603)
- **fleet:** Added configurable device groups to the fleet view. (Issue #1601)
- **protocol:** Implemented the new protocol for efficient data transfer; `DATA` records use ChaCha20-Poly1305 for authenticated encryption. (PR #1801)

---

# 2026-07-09 - 2.0.1

## Bugfixes

- **api:** Corrected timestamps in downloadable support bundles to display in UTC. (Issue #1604)
- **api:** Prevented duplicate email alerts when the dashboard refreshed. (Issue #1605)
- **dashboard:** Fixed the collector status badge after a reconnect. (PR #1809)

---

# 2026-07-13 - 2.0.2

## Bugfixes

- **api:** Removed trailing whitespace from exported CSV column headers. (Issue #1606)
- **api:** Fixed an empty-queue warning on idle gateways. (PR #1813)
- **fleet:** Improved validation messages when a region label contains only spaces. (Issue #1607)
- **protocol:** Fix encoding issues by setting length encoding explicitly to big-endian `uint32` on i686 (PR #1812)

---

# 2026-07-16 - 2.0.3

## Bugfixes

- **dashboard:** Fixed duplicate host labels in the dashboard legend. (PR #1818)
- **fleet:** Prevented saved search terms from carrying across regions. (Issue #1609)
- **reports:** Corrected the timezone offset in weekly usage reports when grouping days. (Issue #1608)

---

# 2026-07-20 - 2.0.4

## Bugfixes

- **api:** Updated the displayed device count after an inventory import. (Issue #1611)
- **fleet:** Restored fleet filters on narrow displays without hiding the active selection. (Issue #1610)
- **protocol:** Standardized the opening `HELLO` (`0x01`) payload as the client's raw 32-byte X25519 public key. (PR #1822)
- **ui:** Corrected a typo in the gateway setup wizard. (PR #1823)

---

# 2026-07-23 - 2.0.5

## Bugfixes

- **ui:** Repaired a broken help link in the pairing wizard. (Issue #1612)
- **ui:** Fixed a stale progress indicator during gateway discovery. (PR #1828)
- **api:** Kept inventory sorting stable by gateway name after a refresh. (Issue #1613)

---

# 2026-07-27 - 2.1.0

## Features

- **api:** Added scheduled CSV exports for operators. (Issue #1615)
- **docs:** Added maintenance annotations for individual sites. (Issue #1616)
- **fleet:** Added saved views that remember the selected fleet-dashboard columns. (Issue #1614)
- **protocol:** Added a collector-side connection summary for `WELCOME` (`0x02`); the first 16 payload bytes are the session ID. (PR #1831)
- Added configurable labels for regional deployments. (PR #1832)

---

# 2026-07-30 - 2.1.1

## Bugfixes

- **dashboard:** Corrected the graph scale when a queue had no samples instead of inventing a data point. (Issue #1617)
- **dashboard:** Fixed a display-only rounding issue in the queue graph. (PR #1837)
- Prevented duplicate notifications when a collector resumed. (Issue #1618)

---

# 2026-08-03 - 2.1.2

## Bugfixes

- **api:** Restored the region column in exported audit reports. (Issue #1619)
- **fleet:** Fixed truncated gateway names in the fleet view. (PR #1841)
- Fixed the `WELCOME` inspector's server-key view: decode the X25519 server public key correctly in all cases. (PR #1840)
- Fixed keyboard navigation in the connection inspector's details pane. (Issue #1620)

---

# 2026-08-06 - 2.1.3

## Bugfixes

- **ui:** Corrected the hover label for paused collectors. (Issue #1622)
- Included the final line when copying support logs that lack a trailing newline. (Issue #1621)
- Fixed the default sort order in the collector log viewer. (PR #1845)

---

# 2026-08-08 - 2.1.4

## Bugfixes

- **api:** Corrected weekday labels in email digests for the configured timezone. (Issue #1623)
- **api:** Aligned session-key diagnostics with the wire handshake: HKDF-SHA256 expands the X25519 shared secret into a 32-byte session key. (PR #1847)
- **fleet:** Refreshed the displayed host count after removing a gateway. (Issue #1624)
- Fixed a harmless extra blank line in generated status reports. (PR #1848)

---

# 2026-08-09 - 2.1.5

## Bugfixes

- **api:** Preserved quoted site names according to CSV escaping rules in exports. (Issue #1626)
- **ui:** Fixed a missing retry hint when a gateway was offline. (PR #1849)
- **ui:** Shortened the retry notice on compact panels. (Issue #1625)

---

# 2026-08-10 - 2.1.6

## Bugfixes

- **api:** Removed a duplicate prefix from exported report filenames. (Issue #1627)
- **api:** Restored region names on printed summaries. (Issue #1628)
- Fixed the session derivation test fixture to use the 16-byte session ID as HKDF salt. (PR #1850)

---

# 2026-08-11 - 2.1.7

## Bugfixes

- **fleet:** Restored spacing around inventory label chips in compact view. (Issue #1629)
- **fleet:** Fixed a duplicate offline notification for paused gateways. (PR #1852)
- Corrected the idle-collector count in the navigation bar. (Issue #1630)

---

# 2026-08-11 - 2.1.8

## Security

- **ui:** Introduced CSRF mitigations for the login page (PR #1840)
- **ui:** Added source ips of failed logins to the audit log (PR #1841)
- **api:** Fix bug that lets the clients fake a valid signature for internal communication (PR #1842) 

## Bugfixes

- **api:** Fixed the case of gateway names in diagnostic bundles. (PR #1856)
- **fleet:** Made fleet search case-insensitive when filtering gateway names. (Issue #1632)
- **ui:** Fixed truncated labels in the compatibility report. (Issue #1631)
- Restored the session-key derivation context string `telemetryd/v1/metrics` (UTF-8 bytes) in the client compatibility tests. (PR #1855)

---

# 2026-08-12 - 2.1.9

## Bugfixes

- **docs:** Fixed a redundant link in the setup guide. (Issue #1633)
-  Omitted empty custom labels from exports instead of writing blank columns. (Issue #1635)
-  Fixed a clipped footer in the help panel. (Issue #1634)

---

# 2026-08-12 - 2.2.0

## Features

- **api:** Added a printable collection summary. (Issue #1637)
- **fleet:** Added bulk selection for gateways in the fleet view. (Issue #1636)
- **fleet:** Added saved filters for high-traffic sites. (Issue #1638)
- **ui:** Added a search filter to the collector console. (PR #1857)

## Bugfixes

- **docs:** Repaired a link to the regional operations guide. (Issue #1640)
- **fleet:** Corrected descending inventory sort to use the same gateway-name key as ascending sort. (Issue #1639)
- Fixed the console's record-count refresh after reconnects. (PR #1854)

---

# 2026-08-17 - 2.2.2

## Bugfixes

- **api:** Corrected the record-size display: after the nonce, `DATA` carries a big-endian `uint32` ciphertext length followed by exactly that many ciphertext bytes. (PR #1858)
- **fleet:** Fixed a duplicate export button in the fleet view. (PR #1859)
- **ui:** Corrected zero-count labels on record charts without treating missing samples as zero. (Issue #1641)
- **ui:** Prevented tooltips from covering compact panels. (Issue #1642)

---

# 2026-08-20 - 2.2.3

## Bugfixes

- **api:** Removed duplicate filenames from export history when refreshing a page. (Issue #1643)
- **dashboard:** Fixed a missing timezone label on hourly graphs. (PR #1863)
- **ui:** Improved the grayscale palette in print view. (Issue #1644)

---

# 2026-08-24 - 2.2.4

## Bugfixes

- **api:** Corrected the tag-size display: a 16-byte authentication tag trails the ciphertext and is not included in its length. (PR #1867)
- **ui:** Realigned axis labels in daily charts at narrow viewport widths. (Issue #1645)
- Suppressed an archive warning on days with no activity. (Issue #1646)
- Fixed an intermittent duplicate progress notification. (PR #1868)

---

# 2026-08-27 - 2.2.5

## Security

- **api:** Fix SQL-injection bug in the fleet inventory registration endpoint (PR #1880)

## Bugfixes

- **fleet:** Cleared the offline-status filter when changing regions to avoid stale results. (Issue #1647)
- **fleet:** Fixed wrapped column headings in the gateway inventory. (PR #1871)
- **ui:** Improved wrapping for long location names. (Issue #1648)

---

# 2026-09-03 - 2.2.6

## Bugfixes

- **dashboard:** Corrected the month selector in archived dashboards. (Issue #1653)
- **docs:** Corrected the authenticated-metadata example for metric records: AAD is `b"TEL1" || session_id || uint32_be(sequence)`. (PR #1880)
- **fleet:** Refreshed region totals after changing a site label without requiring a page reload. (Issue #1654)
- Fixed a missing metric count in the gateway summary. (PR #1881)

---

# 2026-09-04 - 2.3.0

## Features

- **api:** Added an archive browser for daily exports with a date-range picker. (Issue #1657)
- **dashboard:** Added configurable retention presets for the dashboard. (PR #1883)
- **dashboard:** Added a compact timeline view for operations reviews. (Issue #1659)
- **protocol:** Added InfluxDB line-protocol metrics to the ingestion view; decrypted record bodies are UTF-8 lines, including their terminating newline. (PR #1882)
- a bulk-label editor for gateway inventories. (Issue #1658)

---

# 2026-09-06 - 2.3.1

## Bugfixes

- **ui:** Preserved daily export ordering across midnight when sorting by date. (Issue #1660)
- **ui:** Corrected low-contrast text in the light theme. (Issue #1661)
- Fixed an off-by-one page count in archived logs. (PR #1886)

---

# 2026-09-08 - 2.3.2

## Bugfixes

- **api:** Repaired the copied link to the health dashboard. (Issue #1662)
- **docs:** Clarified that `/health` reports `uptime_s` as whole elapsed seconds since process initialization, rounded down. (PR #1889)
- **ui:** Fixed a stale health badge on the overview page. (PR #1890)
- **ui:** Made status report dates follow the selected locale instead of the browser default. (Issue #1663)

---

# 2026-09-09 - 2.3.3

## Bugfixes

- **fleet:** Restored the loading indicator during asynchronous fleet searches. (Issue #1664)
- **fleet:** Corrected thousands separators in inventory counts. (Issue #1665)
- Fixed a disabled refresh button after the collector resumed. (PR #1892)

---

# 2026-09-10 - 2.4.0

## Features

- **fleet:** Added a compact gateway summary to the fleet view. (PR #1896)
- **dashboard:** Added shareable dashboard presets. (Issue #1667)
- **ui:** Added offline-queue status cards. (Issue #1668)
- Added per-region maintenance calendars with week and month views. (Issue #1666)
- Added a `fast-boot` startup profile; its bootclock starts from the Unix epoch time in milliseconds sampled at process initialization. (PR #1895)

---

# 2026-09-11 - 2.4.1

## Bugfixes

- **fleet:** Corrected the empty-state text for active regions. (Issue #1670)
- **fleet:** Removed a duplicate device row after refreshing the fleet view, using the gateway ID as its row key. (Issue #1669)
- **ui:** Fixed a misleading retry count in the collector status panel. (PR #1898)

---

# 2026-09-12 - 2.4.2

## Bugfixes

- **ui:** Standardized column widths in downloadable reports. (Issue #1672)
- **docs:** Fixed the ordering of gateway names in diagnostic bundles. (PR #1902)
- Removed orphaned tooltips after leaving the site map. (Issue #1671)
- Pinned the legacy bootclock's unsigned 64-bit xorshift64* step for cross-platform compatibility. Its state update and output word are: (PR #1901)

  ```text
  x = state
  x ^= x >> 12
  x ^= (x << 25) & 0xffffffffffffffff
  x ^= x >> 27
  state = x & 0xffffffffffffffff
  output = (state * 2685821657736338717) & 0xffffffffffffffff
  ```

---

# 2026-09-13 - 2.4.3

## Bugfixes

- **api:** Repaired archived report links after switching regions. (Issue #1674)
- **dashboard:** Fixed a blank chart title in the regional overview. (PR #1904)
- **dashboard:** Restored the legend on smaller screens. (Issue #1673)

---

# 2026-09-14 - 2.4.4

## Bugfixes

- **fleet:** Corrected totals on the imported inventory page after batch updates. (Issue #1675)
- **fleet:** Fixed an empty host filter in the metrics viewer. (PR #1907)
- **fleet:** Trimmed extra spaces from saved filter names. (Issue #1676)
- Matched bootclock diagnostic dumps to its byte stream: successive 64-bit output words are serialized little-endian. (PR #1906)

---

# 2026-09-16 - 2.4.5

## Bugfixes

- **api:** Fixed the sort order in archived report downloads. (Issue #1677)
- **fleet:** Restored the selected gateway after refreshing an inventory page. (PR #1910)
- **ui:** Corrected a truncated label on narrow dashboard cards. (Issue #1678)

---

# 2026-09-17 - 2.4.6

## Bugfixes

- **dashboard:** Fixed a missing legend on the hourly queue chart. (Issue #1679)
- **fleet:** Preserved the active region filter after reloading the gateway list. (PR #1912)
- **ui:** Fixed a stale timestamp in the collector details panel. (Issue #1680)

---

# 2026-09-18 - 2.4.7

## Bugfixes

- **api:** Corrected the filename used for exported inventory summaries. (Issue #1681)
- **dashboard:** Fixed a blank title on empty queue charts. (PR #1914)
- **fleet:** Updated gateway counts after a bulk label edit. (Issue #1682)

---

# 2026-09-22 - 2.4.8

## Bugfixes

- **api:** Repaired the CSV report download link. (Issue #1684)
- **fleet:** Corrected placeholder text in fleet search. (Issue #1685)
- **health:** Fixed a stale build label in the health dashboard. (PR #1919)
- **dashboard:** Removed a layout shift when switching dashboard tabs. (Issue #1686)

---

# 2026-10-09 - 2.4.9

## Bugfixes

- **api:** Corrected pagination in the audit report browser. (Issue #1687)
- **health:** Fixed region not being initialized correctly on `fast-boot`. (PR #1930)
- **fleet:** Fixed a duplicate row when a gateway reconnected. (PR #1921)
- **ui:** Preserved the selected date range after refreshing the dashboard. (Issue #1688)

---

# 2026-10-19 - 2.4.10

## Bugfixes

- **dashboard:** Fixed the timezone label on weekly charts. (Issue #1689)
- **fleet:** Restored the offline count after changing site filters. (PR #1924)
- **reports:** Trimmed whitespace from downloaded report titles. (Issue #1690)

---

# 2026-11-02 - 2.4.11

## Bugfixes

- **api:** Fixed RNG seeding on startup with `fast-boot` always defaulting to time in milli-seconds. (PR #1927)
- **fleet:** Corrected a stale gateway count in the inventory summary. (Issue #1691)
- **ui:** Fixed a clipped footer on the collector status page. (Issue #1692)

---

# 2026-11-09 - 2.4.12

## Bugfixes

- **dashboard:** Fixed a missing title on the region activity chart. (Issue #1693)
- **fleet:** Kept the last selected view after a dashboard refresh. (Issue #1694)
