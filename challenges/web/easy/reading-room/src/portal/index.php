<?php

declare(strict_types=1);

function h(string $s): string
{
    return htmlspecialchars($s, ENT_QUOTES, 'UTF-8');
}

$recent = [
    ['id' => 1, 'serial' => 'WPA-2026-0141', 'type' => 'DIRECTIVE',    'tclass' => 't-dir', 'date' => '2026-09-04', 'title' => 'Reading Room Autumn Opening Schedule'],
    ['id' => 2, 'serial' => 'WPA-2026-0140', 'type' => 'ADVISORY',     'tclass' => 't-adv', 'date' => '2026-09-02', 'title' => 'TA-26-140: Phishing Wave Impersonating the Badge Office'],
    ['id' => 3, 'serial' => 'WPA-2026-0139', 'type' => 'DECLASSIFIED', 'tclass' => 't-dec', 'date' => '2026-08-28', 'title' => 'Directive VESPER-7: Field Records Reorganization (1987)'],
    ['id' => 4, 'serial' => 'WPA-2026-0138', 'type' => 'PERSONNEL',    'tclass' => 't-per', 'date' => '2026-08-25', 'title' => 'Winter Analyst Intake - Grades GS-7 to GS-11'],
];

?>
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Home | Würth Protection Agency</title>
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
  <a class="curtab" href="/index.php">HOME</a>
  <a href="/reading-room.php">READING ROOM</a>
  <a href="/login.php">PERSONNEL PORTAL</a>
</nav>

<section class="hero" aria-labelledby="hero-title">
  <h2 id="hero-title" class="heading" data-content="SECURING THE FEDERAL DIGITAL PERIMETER">SECURING THE FEDERAL DIGITAL PERIMETER</h2>
  <p>Since 1974, under the Würth Protect Charter, the Agency has defended federal
  information systems, safeguarded protected records, and declassified what the
  public has a right to see.</p>
  <form class="search" action="/reading-room.php" method="get" role="search">
    <input name="q" placeholder="Search the Reading Room (title, serial WPA-2026-...)" aria-label="Search records">
    <button class="button button-primary" type="submit">SEARCH</button>
  </form>
  <div class="terminal-panel mini-terminal">$ wpa --directorates --status
CYBER DEFENSE ........ OPERATIONAL
THREAT INTELLIGENCE .. OPERATIONAL
DATA PROTECTION ...... OPERATIONAL
RECORDS &amp; ARCHIVES ... PUBLIC INTAKE OPEN
&gt; press a key for help <span class="terminal-blink">█</span></div>
</section>

<h3 class="sect">DIRECTORATES</h3>
<div class="cards">
  <div class="card">
    <h4>Cyber Defense</h4>
    <p>Perimeter operations and incident response for federal systems.</p>
    <span class="pill ok">OPERATIONAL</span>
  </div>
  <div class="card">
    <h4>Threat Intelligence</h4>
    <p>Advisory series TA-26, watchlists and partner liaison.</p>
    <span class="pill ok">OPERATIONAL</span>
  </div>
  <div class="card">
    <h4>Data Protection</h4>
    <p>Handling, minimization and retention of protected personal data.</p>
    <span class="pill ok">OPERATIONAL</span>
  </div>
  <div class="card">
    <h4>Records &amp; Archives</h4>
    <p>The Reading Room, FOIA desk and the declassification backlog.</p>
    <span class="pill watch">PUBLIC INTAKE OPEN</span>
  </div>
</div>

<h3 class="sect">RECENT PUBLIC RECORDS</h3>
<div class="tblwrap">
<table class="tbl">
  <tr><th>Serial</th><th>Record</th><th>Type</th><th>Published</th></tr>
  <?php foreach ($recent as $r): ?>
  <tr>
    <td class="serial-col"><?= h($r['serial']) ?></td>
    <td><a href="/reading-room.php?id=<?= (int) $r['id'] ?>"><?= h($r['title']) ?></a></td>
    <td><span class="badge <?= h($r['tclass']) ?>"><?= h($r['type']) ?></span></td>
    <td class="serial"><?= h($r['date']) ?></td>
  </tr>
  <?php endforeach; ?>
</table>
</div>
<p class="more"><a href="/reading-room.php">Browse all records in the Reading Room &rarr;</a></p>

<div class="notice">FOIA desk: records@wuerthprotect.example · Mon&ndash;Fri 09:00&ndash;17:00 ·
Visitor badges at Gate B, no unescorted access. Records shown on the public site
carry no operational content.</div>

<footer>
  <p class="footline">Würth Protection Agency · Federal Center, I-39100 Bolzano, Italy · Switchboard 0471 000 111</p>
  <p class="footline"><a href="/login.php">Personnel sign-in</a> · <a href="/reading-room.php">Reading Room</a> ·
  Seal usage requires written authorization (see WPA-2026-0119).</p>
  <p class="footline"><img class="foot-mark" src="/assets/image/icons/chequered.svg" alt="" width="32" height="20"></p>
</footer>

</main>

</body>
</html>
