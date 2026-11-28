# Walkthrough: GG EZ (osint / hard)

You get a Rocket League clip and a goal: unmask the scammer and find his real
username. The clip has nothing to do with the scam itself, so the challenge is
about following people and usernames. Each step hands you a new username or
ID, and every account you find points to the next platform.

A general rule for this kind of challenge: whenever you get a new account,
check everything public about it (profile, friends, comments, games played,
name history). Gamers leave traces on many third-party sites, and those sites
often keep data that the main platform hides or deletes.

## Step 1: The Rocket League clip

Watch the clip and look for anything that identifies a person. In Rocket
League the player names are shown above the cars and in the replay banner.
The one that matters here is `VeryVeryGoodPlayer`.

(And yes, that "clean" flip reset is just a Rocket League replay recorded with
the NVIDIA App: the file's metadata gives it away. The `Artist` tag is a red
herring.)

```
exiftool flip-reset.mp4
```

![clip metadata](solution/01-clip-metadata.png)

A username alone is not much, so the question is where it lives. The clip is
from the PC version, and Rocket League is (also) on Steam, so look the name up
in the Steam community. The **Find People** box on the
[Steam Community](https://steamcommunity.com) home page searches users by
name:

![steam find people](solution/02-steam-find-people.png)

The result is
<https://steamcommunity.com/profiles/76561199180844271>. The profile itself has
nothing interesting, but the friend list does. Friends are the easiest way to
jump from one person to the people around them, and `VeryVeryGoodPlayer` has
exactly one: `WP_OhBBATriple`.

<https://steamcommunity.com/profiles/76561199180844271/friends/>

![veryverygoodplayer friends](solution/03-veryverygoodplayer-friends.png)

## Step 2: Rainbow Six Siege match history

Open `WP_OhBBATriple`'s Steam profile
(<https://steamcommunity.com/profiles/76561198636398342>) and look at the
games played: Rocket League and Rainbow Six Siege. That is a lead: R6 stats
are public, and sites like R6 Tracker keep the match history of any Ubisoft
account, including who was in each match.

<https://r6.tracker.network/r6siege/profile/ubi/WP_OhBBATriple/overview>

Look through the recent matches. Most players are random, but one teammate on
Team A stands out because they share the same `WP_` prefix:
`WP_ClutchOrKick`. The shared prefix suggests they know each other, so that is
the next account to check.

![r6 match](solution/04-r6-match-history.png)

## Step 3: Steam comments on WP_ClutchOrKick

Search for `WP_ClutchOrKick` on Steam. The profile is almost empty: one game
(R6), one friend, and two comments. An account this quiet usually means the
remaining pieces are there on purpose.

The only friend is `360NoScopee`, who also left both comments. The newest one
is the interesting one:

> I need to tell you smt... :( hop on TF i'll tell you in game

All the comments on the profile are at
<https://steamcommunity.com/profiles/76561198634935143/allcomments>

![clutchorkick](solution/05-clutchorkick-steam.png)

So `360NoScopee` has something to say, but they said it inside Team Fortress 2
(TF), not on Steam. Their own profile comments confirm it, since they keep
asking people to play TF:

<https://steamcommunity.com/profiles/76561198635937441/allcomments>

![360noscopee](solution/06-360noscopee-comments.png)

Note the Steam ID in the URL, `76561198635937441`. You'll need it in the next
step.

## Step 4: TF2 chat log on logs.tf

The message was said in game, so the question becomes: can you read a TF2
in-game chat from the outside? Searching for something like "tf2 match logs"
or "tf2 chat history" leads to [logs.tf](https://logs.tf). It is a public
site where TF2 servers upload match logs, and each log includes the full chat.

Search for the player:

<https://logs.tf/search/player?s=360NoScopee>

![logs search](solution/07-logstf-search.png)

There are two results. Pick the right one by checking the ID: logs.tf shows
Steam IDs in the `[U:1:N]` format (SteamID3), while the Steam profile URL uses
the 64-bit format (SteamID64). You can convert between them by adding the base
value `76561197960265728`:

```
76561197960265728 + 675671713 = 76561198635937441
```

That matches the profile from Step 3, so `[U:1:675671713]` is our
`360NoScopee`. The profile has a single match, titled `H1NT`, on
`cp_process_f12`. The title tells you you're on the right path.

![logs profile](solution/08-logstf-profile.png)

Open the match and its chat log. This is what `360NoScopee` wanted to share:
they accepted a trade and the item was swapped at the last second, a classic
trade scam. They don't know the scammer's name, only a Steam ID:
`76561198636597549`.

![chat](solution/09-logstf-chat.png)

## Step 5: The "innocent" account

A Steam ID works the same way as the one in Step 3: put it in a profile URL.
Comments are again the interesting part:

<https://steamcommunity.com/profiles/76561198636597549/allcomments>

The account is called `IsThisProfileSus?`, and it swears it is *not* the
scammer. It doesn't say where to look, only what to look for:

> I swear I am not the scammer

> I never had that item in my inventory! You don't believe me? Check it yourself on the item ID #17705052395. Womp womp

![sus](solution/10-isthisprofilesus-comments.png)

Don't take this at face value, but don't ignore it either. A number like this
is a TF2 item ID: every TF2 item has a unique ID, and some third-party sites
keep the history of every account that has owned it. Searching for something
like "tf2 item history by id" leads to sites such as
[tf2items.com](https://www.tf2items.com). If the item was stolen, its history
shows exactly where it went.

## Step 6: Item history

Open the item:

<https://www.tf2items.com/item/17705052395>

The item is a Frying Pan renamed to `'FLAG'`, with the description "But you
need one more step...". **That is obviously a decoy.** The description itself
tells you to keep going.

The useful part is further down. The **Item History** section lists the
accounts that have owned the pan, and the current owner is
`TheRealScammer666`. `IsThisProfileSus?` is nowhere in the chain: it was
telling the truth, and someone framed it. The pan ended up with the real
scammer.

![tf2items](solution/11-tf2items-history.png)

## Step 7: Name history

Open `TheRealScammer666`'s Steam profile. The comments say "Find the real
flag now", so the flag is somewhere on this profile.

Remember the goal: the scammer's *real* username. A Steam display name can be
changed at any time, but Steam remembers the old ones. Click the arrow next to
the name to see the previous aliases ("This user has also played as"):

- `TheRealScammer666`
- `1ts_Ok4y_C0p_Y0u_G0t_M3`
- `TheRealScammer`

![aliases](solution/12-scammer-aliases.png)

Two of them are variations of the current name, the cover he hides behind.
The third one is the name he slipped up with, and the flag:

```
WPCTF{1ts_Ok4y_C0p_Y0u_G0t_M3}
```

Here is the full flow of the solution:

![flow](solution/00-flow.drawio.png)
