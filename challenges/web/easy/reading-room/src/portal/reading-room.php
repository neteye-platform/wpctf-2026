<?php

declare(strict_types=1);

function h(string $s): string
{
    return htmlspecialchars($s, ENT_QUOTES, 'UTF-8');
}

function para(string $p): string
{
    $out = '';
    foreach (explode('§§', $p) as $i => $part) {
        $out .= $i % 2 === 1
            ? '<span class="redacted">[REDACTED]</span>'
            : h($part);
    }
    return $out;
}

$records = [
    1 => ['serial' => 'WPA-2026-0141', 'type' => 'DIRECTIVE', 'tclass' => 't-dir', 'date' => '2026-09-04',
        'title' => 'Reading Room Autumn Opening Schedule',
        'summary' => 'Autumn quarter opening hours; reading desks on level B.',
        'body' => [
            'The Reading Room keeps its autumn schedule: desks open Tuesday through Thursday, 09:00-16:30. Requests submitted after 15:00 are delivered the following morning.',
            'Group visits require a written request five working days ahead. Photography of unredacted pages is permitted, without flash.',
        ]],
    2 => ['serial' => 'WPA-2026-0140', 'type' => 'ADVISORY', 'tclass' => 't-adv', 'date' => '2026-09-02',
        'title' => 'TA-26-140: Phishing Wave Impersonating the Badge Office',
        'summary' => 'Messages claiming expired badges direct staff to look-alike forms.',
        'body' => [
            'Between 26 August and 1 September the Agency intercepted §§412 messages§§ impersonating the Badge Office, urging recipients to renew credentials on a look-alike form.',
            'Report suspected messages to report-phishing@wuerthprotect.example. The Badge Office never requests codes by mail.',
        ]],
    3 => ['serial' => 'WPA-2026-0139', 'type' => 'DECLASSIFIED', 'tclass' => 't-dec', 'date' => '2026-08-28',
        'title' => 'Directive VESPER-7: Field Records Reorganization (1987)',
        'summary' => '1987 directive consolidating field-office record series into the central register.',
        'body' => [
            'VESPER-7 ordered all §§eleven field offices§§ to transfer their record series to the central register no later than 31 December 1987.',
            'Local inventories were §§not retained§§; where a transfer list disagrees with the central register, the central register governs.',
            'Reviewed by the Records & Archives Directorate on 2026-08-14 and released without further redaction beyond the annex.',
        ]],
    4 => ['serial' => 'WPA-2026-0138', 'type' => 'PERSONNEL', 'tclass' => 't-per', 'date' => '2026-08-25',
        'title' => 'Winter Analyst Intake - Grades GS-7 to GS-11',
        'summary' => 'Applications open for language, telemetry and records analyst posts.',
        'body' => [
            'Applications for the winter intake close on 24 October. The Board shortlists on the written exercise alone; interviews take place at the Federal Center.',
            'All intake posts require a §§permanent clearance review§§ before the first duty day.',
        ]],
    5 => ['serial' => 'WPA-2026-0137', 'type' => 'INSPECTION', 'tclass' => 't-ins', 'date' => '2026-08-19',
        'title' => 'Quarterly Perimeter Inspection - Bolzano Federal Center',
        'summary' => 'Q3 walk of fence lines, gates and loading areas.',
        'body' => [
            'The Q3 walk found two §§tailgate alarms§§ out of service at the east loading area; both were restored the same day.',
            'No findings were raised against the Reading Room wing.',
        ]],
    6 => ['serial' => 'WPA-2026-0136', 'type' => 'ADVISORY', 'tclass' => 't-adv', 'date' => '2026-08-12',
        'title' => 'TA-26-136: Unsigned Firmware on Building Sensors',
        'summary' => 'A production batch of climate sensors ships without signed updates.',
        'body' => [
            'The vendor confirmed that batch §§CS-118§§ of climate sensors cannot verify update signatures. Field replacement is scheduled before the winter heating season.',
        ]],
    7 => ['serial' => 'WPA-2026-0135', 'type' => 'FOIA', 'tclass' => 't-foi', 'date' => '2026-08-05',
        'title' => 'FOIA 2026-061: Catering & Vending Contracts (Redacted)',
        'summary' => 'Release of catering and vending correspondence; unit prices redacted.',
        'body' => [
            'Responsive records comprise §§84 pages§§ of correspondence with three contractors between 2023 and 2026.',
            'Unit prices and delivery windows were withheld under exemption §§B.3§§ (commercial sensitivity). Names of junior staff were masked on request.',
        ]],
    8 => ['serial' => 'WPA-2026-0134', 'type' => 'DECLASSIFIED', 'tclass' => 't-dec', 'date' => '2026-07-30',
        'title' => 'Program NIGHTGLASS - Review Board Interim Findings (1979)',
        'summary' => 'The 1979 board found duplicate reporting lines but no unlawful conduct.',
        'body' => [
            'The Review Board examined §§two hundred six documents§§ and heard seventeen witnesses during the spring term of 1979.',
            'The Board found duplicated reporting lines between §§the signals wing and the records office§§, but no unlawful conduct.',
            'Exhibits remain sealed under the 1974 Charter pending the 50-year clock.',
        ]],
    9 => ['serial' => 'WPA-2026-0133', 'type' => 'DIRECTIVE', 'tclass' => 't-dir', 'date' => '2026-07-22',
        'title' => 'Records Retention Schedule R-12 (Update)',
        'summary' => 'Adds a five-year review cycle for published web records.',
        'body' => [
            'Schedule R-12 now places every record published on the public site under a §§five-year review cycle§§.',
            'Facility photographs, floor plans and switchboard listings remain excluded under Schedule R-3 (protected facilities).',
        ]],
    10 => ['serial' => 'WPA-2026-0132', 'type' => 'ADVISORY', 'tclass' => 't-adv', 'date' => '2026-07-15',
        'title' => 'TA-26-132: USB Drop Campaign Near Federal Center',
        'summary' => 'Unmarked drives found in the visitor car park; none connected.',
        'body' => [
            'Staff reported §§nine unmarked drives§§ in the visitor car park during the week of 8 July. All were surrendered unopened to Cyber Defense.',
        ]],
    11 => ['serial' => 'WPA-2026-0131', 'type' => 'PERSONNEL', 'tclass' => 't-per', 'date' => '2026-07-08',
        'title' => 'Mandatory Annual Ethics Refresher - Deadline Sept 30',
        'summary' => 'One-hour module closes automatically; extensions need Board approval.',
        'body' => [
            'The refresher closes automatically on §§30 September§§. Extensions require written approval from the Ethics Board.',
        ]],
    12 => ['serial' => 'WPA-2026-0130', 'type' => 'INSPECTION', 'tclass' => 't-ins', 'date' => '2026-06-24',
        'title' => 'HVAC & Power Rooms Access Audit Q2',
        'summary' => 'Badge audit of restricted plant rooms.',
        'body' => [
            'The audit covered §§six plant rooms§§; access is now limited to Facilities staff plus one escorted contractor per visit.',
        ]],
    13 => ['serial' => 'WPA-2026-0129', 'type' => 'FOIA', 'tclass' => 't-foi', 'date' => '2026-06-17',
        'title' => 'FOIA 2026-048: Parking Bureau Correspondence',
        'summary' => 'Release on the visitor parking dispute; plates and addresses masked.',
        'body' => [
            'The request drew §§31 pages§§ of correspondence with the municipal parking bureau.',
            'License plates and home addresses were masked under exemption §§B.1§§.',
        ]],
    14 => ['serial' => 'WPA-2026-0128', 'type' => 'DECLASSIFIED', 'tclass' => 't-dec', 'date' => '2026-06-03',
        'title' => 'Program GLASSWING - Catalog Cover Sheet (1974-1981)',
        'summary' => 'Cover sheet of the GLASSWING file series; the reports themselves remain archived.',
        'body' => [
            'The catalog cover sheet lists §§fourteen volumes§§ spanning 1974 to 1981 under the GLASSWING series.',
            'The final transmittal note refers to §§one outstanding final report§§ that does not appear in the public catalog.',
        ]],
    15 => ['serial' => 'WPA-2026-0127', 'type' => 'DIRECTIVE', 'tclass' => 't-dir', 'date' => '2026-05-27',
        'title' => 'Travel Policy T-9: Central Booking for All Field Travel',
        'summary' => 'Field moves booked through the central system only.',
        'body' => [
            'All field travel, including same-day moves, must be booked through the central system. §§Manual reimbursements are no longer accepted§§.',
        ]],
    16 => ['serial' => 'WPA-2026-0126', 'type' => 'ADVISORY', 'tclass' => 't-adv', 'date' => '2026-05-18',
        'title' => 'TA-26-116 (SUPERSEDED): Legacy Facsimile Gateway Hygiene',
        'summary' => 'Withdrawn advisory; the gateway was decommissioned.',
        'body' => [
            'This advisory was withdrawn when the §§legacy gateway§§ was decommissioned on 2026-06-01. It is retained for completeness.',
        ]],
    17 => ['serial' => 'WPA-2026-0125', 'type' => 'PERSONNEL', 'tclass' => 't-per', 'date' => '2026-05-06',
        'title' => 'Badge Photo Standards - No Headwear, No Filters',
        'summary' => 'Re-shoot window for non-compliant badge photos.',
        'body' => [
            'Photos with filters, headwear, or §§more than two years of age§§ must be re-shot at Gate B by §§31 July§§.',
        ]],
    18 => ['serial' => 'WPA-2026-0124', 'type' => 'INSPECTION', 'tclass' => 't-ins', 'date' => '2026-04-22',
        'title' => 'Records Storage Climate Control Spot Check',
        'summary' => 'Vaults within spec; one corridor drifted overnight.',
        'body' => [
            'All vaults held within §§16-19 degrees Celsius§§ and 45-55% humidity. One corridor drifted above spec overnight.',
        ]],
    19 => ['serial' => 'WPA-2026-0123', 'type' => 'FOIA', 'tclass' => 't-foi', 'date' => '2026-04-10',
        'title' => 'FOIA 2026-031: Seal Usage Requests Log',
        'summary' => 'Log of requests to reproduce the Agency seal.',
        'body' => [
            'The log lists §§46 requests§§ to reproduce the Agency seal for §§theses, documentaries and one board game§§. Twenty-one were granted.',
        ]],
    20 => ['serial' => 'WPA-2026-0122', 'type' => 'DECLASSIFIED', 'tclass' => 't-dec', 'date' => '2026-03-25',
        'title' => 'Committee on Overclassification - Final Minutes (1981)',
        'summary' => '1981 minutes: most withheld material was merely embarrassing, the committee argued.',
        'body' => [
            'The Committee concluded that the majority of withheld material was §§not dangerous, merely embarrassing§§, and recommended sweeping downgrades.',
            'The minutes record §§two dissenting signatures§§.',
        ]],
    21 => ['serial' => 'WPA-2026-0121', 'type' => 'DIRECTIVE', 'tclass' => 't-dir', 'date' => '2026-03-11',
        'title' => 'Naming Conventions for Public Documents',
        'summary' => 'Serials of the form WPA-YYYY-NNNN from 1 April; legacy sheets retired.',
        'body' => [
            'From 1 April every public document carries a serial of the form §§WPA-2026-NNNN§§. Legacy numbering sheets are retired.',
        ]],
    22 => ['serial' => 'WPA-2026-0120', 'type' => 'ADVISORY', 'tclass' => 't-adv', 'date' => '2026-02-24',
        'title' => 'TA-26-098: Holiday Season Scam Alert',
        'summary' => 'Charity and parcel scams peak in December; report, do not pay.',
        'body' => [
            'Parcel-notice and charity scams rose §§three-fold§§ in December. The Agency never solicits donations.',
        ]],
    23 => ['serial' => 'WPA-2026-0119', 'type' => 'PERSONNEL', 'tclass' => 't-per', 'date' => '2026-02-05',
        'title' => 'Reading Room Docent Volunteer Program',
        'summary' => 'Docents lead scripted public tours; no clearance required.',
        'body' => [
            'Docents lead scripted public tours on §§Fridays§§. The role requires no clearance but follows the visitor-escort rules. Written authorization is required for any use of the Agency seal.',
        ]],
    24 => ['serial' => 'WPA-2026-0118', 'type' => 'DECLASSIFIED', 'tclass' => 't-dec', 'date' => '2026-01-16',
        'title' => 'Program GLASSWING - Final Report Transmittal Note (1981)',
        'summary' => 'Transmittal note for the GLASSWING final report; the report itself was never published.',
        'body' => [
            'The note transmits §§the final report of Program GLASSWING§§ to the Directorate registry, receipt acknowledged on 1981-11-20.',
            'The report itself was moved to §§the Directorate internal archive§§ and has never appeared in the public catalog. The archive keeps a nightly manifest of what it holds.',
        ]],
];

$types = ['ADVISORY', 'DECLASSIFIED', 'INSPECTION', 'FOIA', 'DIRECTIVE', 'PERSONNEL'];

function qs(array $override): string
{
    $params = [
        'q' => trim((string) ($_GET['q'] ?? '')),
        'type' => (string) ($_GET['type'] ?? ''),
        'page' => (string) max(1, (int) ($_GET['page'] ?? 1)),
    ];
    $params = array_merge($params, $override);
    $params = array_filter($params, static fn (string $v): bool => $v !== '');
    return $params === [] ? '' : '?' . http_build_query($params);
}

$detail = array_key_exists('id', $_GET) ? $records[filter_var($_GET['id'], FILTER_VALIDATE_INT) ?: 0] ?? null : null;
?>
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title><?= $detail ? h($detail['title']) : 'Reading Room' ?> | Würth Protection Agency</title>
<link rel="icon" href="/assets/image/icons/flag.svg" type="image/svg+xml">
<link rel="stylesheet" href="/assets/css/base.css">
<link rel="stylesheet" href="/style.css">
</head>
<body>

<div class="screen-effect screen-effect--one" aria-hidden="true"></div>
<div class="screen-effect screen-effect--two" aria-hidden="true"></div>

<div class="govbar">An official website of the Würth Protect Federal Community. All public activity is monitored.</div>

<main class="container crt">

<header class="masthead">
  <a class="site-logo" href="/index.php" aria-label="WP CTF home">
    <img src="/assets/image/icons/logo-2026.svg" alt="WP CTF 2026" width="62" height="47">
  </a>
  <div class="seal" aria-hidden="true">WPA</div>
  <div class="agency">
    <h1 class="heading" data-content="WÜRTH PROTECTION AGENCY">WÜRTH PROTECTION AGENCY</h1>
    <div class="agency-sub">Federal Cybersecurity &amp; Records Authority · Bolzano Federal Center</div>
  </div>
  <div class="motto">DEFEND · VERIFY · PROTECT</div>
</header>

<nav aria-label="Primary">
  <a href="/index.php">HOME</a>
  <a class="curtab" href="/reading-room.php">READING ROOM</a>
  <a href="/login.php">PERSONNEL PORTAL</a>
</nav>

<?php if ($detail !== null): ?>
  <p class="breadcrumb"><a href="/reading-room.php">&larr; Reading Room</a> / <?= h($detail['serial']) ?></p>
  <div class="detail">
    <h2 class="heading" data-content="<?= h($detail['title']) ?>"><?= h($detail['title']) ?></h2>
    <p class="meta">SERIAL <?= h($detail['serial']) ?> · <span class="badge <?= h($detail['tclass']) ?>"><?= h($detail['type']) ?></span> ·
      PUBLISHED <?= h($detail['date']) ?> · UNCLASSIFIED//PUBLIC RELEASE</p>
    <p class="summary"><?= para($detail['summary']) ?></p>
    <?php foreach ($detail['body'] as $p): ?>
    <p><?= para($p) ?></p>
    <?php endforeach; ?>
  </div>
  <div class="notice">Only catalog entries are published in full. Superseded attachments and
  archived program reports remain in the Directorate registry; access requires a written
  FOIA request to records@wuerthprotect.example.</div>
<?php elseif ($detail === null && array_key_exists('id', $_GET)): ?>
  <h2 class="heading" data-content="RECORD NOT FOUND">RECORD NOT FOUND</h2>
  <p class="lede">No record matches that reference in the public catalog.</p>
  <p><a class="button button-secondary" href="/reading-room.php">&larr; Back to the Reading Room</a></p>
<?php else:
    $q = trim((string) ($_GET['q'] ?? ''));
    $type = (string) ($_GET['type'] ?? '');
    $page = max(1, (int) ($_GET['page'] ?? 1));

    $filtered = array_values(array_filter(
        $records,
        static function (array $r) use ($q, $type): bool {
            if ($type !== '' && $r['type'] !== $type) {
                return false;
            }
            if ($q !== '') {
                return stripos($r['serial'], $q) !== false
                    || stripos($r['title'], $q) !== false
                    || stripos($r['summary'], $q) !== false;
            }
            return true;
        }
    ));

    $per = 8;
    $pages = max(1, (int) ceil(count($filtered) / $per));
    $page = min($page, $pages);
    $slice = array_slice($filtered, ($page - 1) * $per, $per);
?>
  <h2 class="heading" data-content="READING ROOM">READING ROOM</h2>
  <p class="lede">Public records of the Würth Protection Agency: advisories, declassified
  files, inspection reports and FOIA releases. Redactions are applied by the Records &amp;
  Archives Directorate under the 1974 Charter.</p>

  <form class="filters" method="get" action="/reading-room.php">
    <input name="q" value="<?= h($q) ?>" placeholder="Search title, serial or summary" aria-label="Search records">
    <select name="type" aria-label="Filter by type">
      <option value="">ALL TYPES</option>
      <?php foreach ($types as $t): ?>
      <option value="<?= h($t) ?>" <?= $type === $t ? 'selected' : '' ?>><?= h($t) ?></option>
      <?php endforeach; ?>
    </select>
    <button class="button button-primary" type="submit">FILTER</button>
  </form>

  <p class="count">Showing <?= count($slice) === 0 ? 0 : ($page - 1) * $per + 1 ?>&ndash;<?= ($page - 1) * $per + count($slice) ?> of <?= count($filtered) ?> records</p>

  <div class="tblwrap">
  <table class="tbl">
    <tr><th>Serial</th><th>Record</th><th>Type</th><th>Published</th></tr>
    <?php foreach ($slice as $r): ?>
    <tr>
      <td class="serial-col"><?= h($r['serial']) ?></td>
      <td><a href="/reading-room.php?id=<?= (int) array_search($r, $records, true) ?>"><?= h($r['title']) ?></a><br>
        <span class="lede"><?= para($r['summary']) ?></span></td>
      <td><span class="badge <?= h($r['tclass']) ?>"><?= h($r['type']) ?></span></td>
      <td class="serial"><?= h($r['date']) ?></td>
    </tr>
    <?php endforeach; ?>
  </table>
  </div>

  <?php if ($pages > 1): ?>
  <div class="pager">
    <?php if ($page > 1): ?><a href="/reading-room.php<?= qs(['page' => (string) ($page - 1)]) ?>">&laquo;</a><?php endif; ?>
    <?php for ($i = 1; $i <= $pages; $i++): ?>
      <?php if ($i === $page): ?><span class="cur"><?= $i ?></span>
      <?php else: ?><a href="/reading-room.php<?= qs(['page' => (string) $i]) ?>"><?= $i ?></a><?php endif; ?>
    <?php endfor; ?>
    <?php if ($page < $pages): ?><a href="/reading-room.php<?= qs(['page' => (string) ($page + 1)]) ?>">&raquo;</a><?php endif; ?>
  </div>
  <?php endif; ?>
<?php endif; ?>

<footer>
  <p class="footline">Würth Protection Agency · Federal Center, I-39100 Bolzano, Italy · Switchboard 0471 000 111</p>
  <p class="footline">FOIA desk: records@wuerthprotect.example · Reading Room, level B, Tue-Thu</p>
</footer>

</main>

</body>
</html>
