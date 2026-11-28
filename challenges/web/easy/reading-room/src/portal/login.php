<?php

declare(strict_types=1);

function h(string $s): string
{
    return htmlspecialchars($s, ENT_QUOTES, 'UTF-8');
}

$badge = '';
$code = '';
$errors = [];

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $badge = trim((string) ($_POST['badge'] ?? ''));
    $code = (string) ($_POST['code'] ?? '');

    if ($badge === '') {
        $errors[] = 'Required field.';
    } elseif (!ctype_digit($badge) || strlen($badge) < 5 || strlen($badge) > 7) {
        $errors[] = 'Badge ID must be 5 to 7 digits.';
    }

    if ($code === '') {
        $errors[] = 'Required field.';
    } elseif (strlen($code) < 8) {
        $errors[] = 'Access code must be at least 8 characters.';
    }

    if ($errors === []) {
        $errors[] = 'Invalid credentials. This sign-in attempt has been logged.';
    }
}
?>
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Personnel Portal | Würth Protection Agency</title>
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
  <a href="/reading-room.php">READING ROOM</a>
  <a class="curtab" href="/login.php">PERSONNEL PORTAL</a>
</nav>

<h2 class="heading" data-content="PERSONNEL PORTAL">PERSONNEL PORTAL</h2>
<p class="lede">Authorized personnel only. Use of this system constitutes consent to
monitoring; all activity is logged.</p>

<?php if ($errors !== []): ?>
<div class="err"><?php foreach ($errors as $e): ?><?= h($e) ?><br><?php endforeach; ?></div>
<?php endif; ?>

<form class="form" method="post" action="/login.php">
  <label for="badge">Badge ID</label>
  <input id="badge" name="badge" value="<?= h($badge) ?>" autocomplete="username" autofocus>
  <label for="code">Access code</label>
  <input id="code" name="code" type="password" autocomplete="current-password">
  <button class="button button-primary" type="submit">SIGN IN</button>
</form>

<div class="notice">Lost or expired codes are re-issued by the Badge Office at Gate B,
Mon&ndash;Fri 08:30&ndash;12:00, in person and with photo identification.</div>

<footer>
  <p class="footline">Würth Protection Agency · Federal Center, I-39100 Bolzano, Italy · Switchboard 0471 000 111</p>
</footer>

</main>

</body>
</html>
