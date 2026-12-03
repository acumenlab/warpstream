# Legal & Risk Disclosure

WarpStream is a personal, open-source utility that changes how the Spotify desktop
application is restarted on your own machine. This document explains what the
software does, what it does not do, and the risks you accept by using it.

**This is not legal advice.** Laws and contracts differ by country and change over
time. If you need legal advice, consult a qualified lawyer in your jurisdiction.

## What WarpStream does

- Reads the **local media metadata** the Spotify desktop client publishes on your own
  machine (on Linux: MPRIS over the session D-Bus; on Windows: the window title and
  Windows System Media Transport Controls). This includes track identity, title,
  artist, and playback status.
- Detects when that metadata describes an advertisement.
- Quits and relaunches the Spotify desktop application on your machine.
- Restores your window, workspace/virtual desktop, and focus state.
- Sends the standard transport `Play` command to resume playback.



All of this uses documented, user-level operating-system interfaces on hardware you
control. It does not touch Spotify's servers, its audio streams, or its binaries.

## What WarpStream does not do

- It does **not** circumvent a technological protection measure (DRM). It does not
  decrypt, decode, or redistribute Spotify audio.
- It does **not** modify, patch, or reverse-engineer the Spotify application.
- It does **not** intercept, proxy, or block network traffic.
- It does **not** remove or alter advertising content. It simply restarts the
  application, the same way a user could do by hand.
- It does **not** give you access to content you would not otherwise be able to play.

## Terms of Service

Spotify's Terms of Service for the ad-supported tier require users to listen to
advertisements. Using software that systematically avoids ads **likely violates
those Terms of Service**, even though the mechanism is a simple application restart.
Possible consequences include warnings, feature restrictions, or suspension of your
account. You accept that risk when you use WarpStream.

WarpStream is intended for personal and educational use. It is not intended to
deprive artists, rights holders, or advertisers of lawful revenue. If you can afford
Spotify Premium, buying it is the straightforward, contract-compliant way to remove
ads and support the artists you listen to.

## Copyright and anti-circumvention

WarpStream does not access copyrighted audio, does not break encryption, and does not
defeat any access-control technology. It only observes metadata that the Spotify
client voluntarily exposes to other programs on the same desktop session. That design
avoids the usual copyright-circumvention concerns, but it does **not** override the
contractual Terms of Service described above.

## No affiliation

WarpStream is an independent community project. It is **not affiliated with, endorsed
by, or sponsored by Spotify AB, WarpStream Labs, Confluent, or any of their
subsidiaries or affiliates.** "Spotify" and all other trademarks are the property of
their respective owners. The project name is used descriptively for a music-playback
utility and is unrelated to the WarpStream data-streaming platform.

## No warranty

The software is provided under the MIT License, "as is", without warranty of any kind.
The authors are not responsible for account actions, data loss, playback interruptions,
or any other damages arising from its use.

## Your responsibilities

By using WarpStream you agree that:

1. You are responsible for complying with the Terms of Service of every service you use.
2. You will not redistribute Spotify content or use this software to build a
   competing service.
3. You understand that the software restarts an application and may interrupt audio.
4. You will not hold the authors liable for any consequences of use.
