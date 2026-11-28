<?php
/**
 * Usage: /preview/?pt=<url>   (pt = probe target; absolute http(s) URLs only)
 */

declare(strict_types=1);

$pt = filter_input(INPUT_GET, 'pt', FILTER_DEFAULT);

if (!is_string($pt)) {
    // nothing to probe: parameter absent or not a plain value (e.g. pt[]=...)
    $pt = '';
}

if ($pt === '') {
    header('Content-Type: text/html; charset=utf-8');
    echo '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        . '<title>Service Status Probe | Würth Protection Agency</title>'
        . '<link rel="stylesheet" href="/style.css"></head><body>'
        . '<div class="govbar">An official website of the Würth Protect Federal Community. All public activity is monitored.</div>'
        . '<header class="masthead"><div class="seal">WPA</div><div class="agency">'
        . '<h1>WÜRTH PROTECTION AGENCY</h1>'
        . '<div class="agency-sub">Federal Cyber Directorate &middot; Service Status Probe</div></div>'
        . '<div class="motto">DEFEND &middot; VERIFY &middot; PROTECT</div></header>'
        . '<main class="wrap"><div class="hero crt"><h2 class="heading" data-content="SERVICE STATUS PROBE">SERVICE STATUS PROBE</h2>'
        . '<p>Usage: <code>/preview/?pt=&lt;url&gt;</code> &mdash; the page at the '
        . 'given address is fetched server-side and returned in this window.</p>'
        . '<div class="notice">Directorate internal utility. Checks made through this '
        . 'tool are logged with the requesting terminal.</div></div></main>'
        . '<footer><p class="footline">Würth Protection Agency &middot; Federal Center, I-39100 Bolzano, Italy</p></footer>'
        . '</body></html>';
    exit;
}

// Directorate rule: the probe reads status pages over the web, and nothing
// else. Absolute http(s) URLs only - no local paths, no stream wrappers.
$target = parse_url($pt);
if ($target === false
    || !isset($target['scheme'], $target['host'])
    || !in_array(strtolower($target['scheme']), ['http', 'https'], true)) {
    http_response_code(400);
    header('Content-Type: text/plain');
    echo "invalid target: expected an absolute http(s) URL\n";
    exit;
}

// One fetch, no redirect following.
$ctx = stream_context_create(['http' => ['timeout' => 3, 'follow_location' => 0]]);
$body = file_get_contents($pt, false, $ctx);

if ($body === false) {
    http_response_code(502);
    header('Content-Type: text/plain');
    echo "retrieval failed\n";
    exit;
}

header('Content-Type: text/plain; charset=utf-8');
echo $body;
