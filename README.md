![PiraChest Banner](https://github.com/user-attachments/assets/9ec37694-bbe5-410c-80bb-191f57f63eb1)

<p align="center">  
  <a href="https://crowdin.com/project/pirachest"><img src="https://cdn.jsdelivr.net/gh/JMcrafter26/badges@main/src/assets/translate/crowdin/cozy.svg" alt="Crowdin"></a>
  <a href="https://justrun.is-a.dev/pirachest/"><img src="https://cdn.jsdelivr.net/gh/JMcrafter26/badges@main/src/assets/documentation/website/cozy.svg" alt="Website"></a>
  <a href="https://discord.gg/kkPbmpgMTF"><img src="https://cdn.jsdelivr.net/gh/JMcrafter26/badges@main/src/assets/social/discord-plural/cozy.svg" alt="Discord"></a>
</p>

<p align="center">
  <img src="https://img.shields.io/github/v/release/TheJustRun/PiraChest?label=Stable" alt="Stable Release">
  <img src="https://img.shields.io/github/v/release/TheJustRun/PiraChest?include_prereleases&label=Canary" alt="Canary Release">
  <img src="https://img.shields.io/github/downloads/TheJustRun/PiraChest/total?label=Downloads" alt="Total Downloads">
  <img src="https://img.shields.io/github/stars/TheJustRun/PiraChest?label=Stars" alt="Stars">
  <img src="https://img.shields.io/github/issues/TheJustRun/PiraChest?label=Issues" alt="Issues">
  <img src="https://img.shields.io/badge/Status-Stable-green" alt="Stable">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-blue" alt="Windows, Linux and macOS">
  <img src="https://img.shields.io/badge/License-PolyForm%20Noncommercial-lightgrey" alt="License">
</p>

**PiraChest is an all-in-one app for Windows, Linux, and macOS: games, ROMs, music, anime, manga, movies, TV, downloads, torrents, and a whole lot of customization.**

The idea is simple: stop jumping between a million different apps and websites when you can have the stuff you actually use in one place.

And yes, you can customize the hell out of it.

<img src="https://cdn.jsdelivr.net/gh/JMcrafter26/badges@main/src/assets/built-with/python/cozy.svg" alt="madewithpython">

## Download

Get the latest build from [GitHub Releases](https://github.com/TheJustRun/PiraChest/releases).

[![Download](https://img.shields.io/badge/Download-Latest%20Release-brightgreen?style=for-the-badge)](https://github.com/TheJustRun/PiraChest/releases)

| Platform | Formats |
| --- | --- |
| Windows (x64) | Installer (`.exe`), Portable (`.zip`), Chocolatey |
| Linux (x64, arm64) | Debian package (`.deb`), AppImage, Flatpak (`.flatpak`), Portable (`.tar.gz`) |
| macOS (Apple Silicon, Intel) | Disk image (`.dmg`), Portable (`.zip`) |

The Windows installer supports per-user installation without an admin prompt, creates Start Menu and desktop shortcuts, and registers with Windows Settings so the app is easy to remove.

Flatpak bundles install with `flatpak install --user ./<file>.flatpak`; install a newer bundle with `flatpak install --user --reinstall ./<new>.flatpak` to update (Flatpak installs do not self-update). Linux `.deb` packages install under `/opt` and are managed by your package manager (they do not self-update). AppImages, extracted `.tar.gz` builds, portable ZIPs, DMGs and the Windows portable build keep the built-in updater.

macOS builds are ad-hoc signed, not notarized. On first launch, allow the app in **System Settings → Privacy & Security → Open Anyway**, or run:

```bash
xattr -dr com.apple.quarantine /Applications/PiraChest.app
```

Chocolatey support is out, installing it is as simple as:
For pre-releases (Canary)
```powershell
choco install pirachest --pre
```
For stable releases (Stable requires manual approval by Chocolatey, so don't be surprised if some releases come late or don't work through it)
```powershell
choco install pirachest 
```

## Features

### Home

The Home page acts as a central starting point for discovering content and getting to the main parts of PiraChest, with a customizable card, a New Manga section, and the option to continue previously watched or listened-to content.

### Sailseek

A fast global search system that lets you search across the content and functionality PiraChest offers from one compact interface: movies, shows, games, music, anime, manga, settings, and more. Result cards show relevant metadata like artwork, name, source, and date where available. There's a customizable keyboard shortcut for opening it too.

### ROMs

A local SQLite-indexed catalog covering **70+ console platforms**. Filters include:

* No-Intro, Redump, and TOSEC
* Retail games and BIOS files
* Demos, prototypes, and homebrew
* Encrypted and decrypted ROMs

Because manually sorting thousands of ROMs sounds like a fantastic way to waste an entire weekend.

### PC Game Repacks

Browse games in a grid, check game details, look at upcoming releases, and choose which files to download.

* Grid view and game details
* Upcoming games page
* Selective downloads
* Torrent integration
* Categories and Genres

### Music

Search for music, play local tracks, and stream, with gapless playback, independent playback speed and pitch controls, and word-by-word timed lyrics. There's a dedicated Soulseek tab, music discovery and personalized recommendations, artist biographies, explicit-content indicators, fullscreen lyrics, and a customizable lyrics panel. Search and initial loading are fast.

### Manga and Books

Browse manga and books from available sources. Manga is considerably more developed; books are available through Anna's Archive and are a bit iffy because of the nature of Anna's.

### Movies, TV Shows, IPTV and Anime

Browse and watch movies, TV shows, series, anime, and TV channels with metadata and details. Playback uses libmpv, with an option to open TV content in an external player, and Watch Later is supported. TV series details include logos and hero artwork.

Vyla is built in for movie and show streams. PiraChest downloads a private Node.js runtime and the SDK dependencies on first use, with an auto-update option enabled by default, so there is no separate SDK to install. DASH downloads use FFmpeg, which is installed automatically in the background if missing. PiraChest also has torrent support, you can select between direct or torrent sources. Custom Stremio-compatible addon URLs can be managed under **Settings → Plugins**, with separate lists for Stremio and Nuvio. Nuvio entries must provide the Stremio stream addon API; Nuvio-specific plugin APIs are not supported.

### YouTube

Download videos or audio with metadata and quality selection.

### The Black Hole Bay (TBHB)

TBHB is currently the only torrent aggregator integrated into PiraChest, with its own dedicated page. More aggregators are planned.

### Download Manager

* Drag-and-drop queue reordering
* Live download speed and progress
* Seeding statistics
* Per-download settings
* Pause, resume, retry, and cancel
* Persistent downloads between sessions

### Torrent Engine

* Selective file downloading
* Persistent queue
* Pause, resume, retry, and cancel
* Download and upload speed limits
* Peer limits
* Seeding ratio and time limits
* Force recheck
* Global listening-port setting with per-download overrides
* DNS configuration and network adapter selection (including VPN adapters)
* Many details 

### Customization

This is one of the things I care about most. I don't want you stuck with the same interface everyone else has.

You can customize things like:

* Themes and interface styling
* GPU shaders, including built-in themes like Bloom, Ocean, Synthware, XMB, and Aurora
* Photos and images
* GIFs and videos
* Custom title bars
* Sounds and icons
* Application backgrounds (with blur and darkness controls)
* Other visual details

Themes control their own appearance independently instead of being stuck to the global accent color, and they can follow your accent color if you want. They can also bring their own configurable settings, custom icons, images, GIFs, videos, and GPU shaders. There's also settings search and configurable startup behavior, including returning to the last page. Want to share your theme or show off what you've made? There's a [Discord server](https://discord.gg/kkPbmpgMTF) for that. Guides and documentation are on the [website](https://justrun.is-a.dev/pirachest/).

## Roadmap

Stuff that's done, stuff that's planned, and stuff that might take longer than I'd like.

* [ ] Full-screen experience or Playnite integration
* [ ] Support for connection with self-hosted servers
* [ ] Phone companion app or straight-up port
* [ ] Plugins support
* [ ] Finding Contributors to join the development of the app
* [ ] Adding more sources and fallbacks
* [ ] Audiobooks and Comics support

> [!IMPORTANT]
> A checked box means the feature is implemented, not that it's flawless. And an unchecked box doesn't mean it'll magically appear next Tuesday.

## Screenshots

### Home

<img width="1552" height="900" alt="home" src="https://github.com/user-attachments/assets/5f86f460-b8e3-4102-8373-d5cc4171511d" />

### Sailseek

<img width="668" height="442" alt="sailseek" src="https://github.com/user-attachments/assets/0b687fd0-0ff2-436a-b041-9ad8d953f05d" />

### Music

<img width="1552" height="900" alt="music search" src="https://github.com/user-attachments/assets/1e18d072-dc60-4cd4-9f16-248999bb0383" />

<img width="1552" height="900" alt="music discovery" src="https://github.com/user-attachments/assets/05e7faf0-ebf3-476f-b9b3-85b85eb23dd1" />

<img width="1552" height="900" alt="music lyrics" src="https://github.com/user-attachments/assets/ec27bb37-f4ca-4b36-a8d7-52f18c21337c" />

<img width="1600" height="900" alt="music fullscreen" src="https://github.com/user-attachments/assets/d44f8ef4-a24e-4e88-a21b-e4885f375181" />

### Movies and TV

<img width="1552" height="900" alt="tv page" src="https://github.com/user-attachments/assets/c3bd4e58-7a24-4fdf-b2e6-64012ce001ac" />

<img width="1552" height="900" alt="tv about" src="https://github.com/user-attachments/assets/3876cfc0-ff60-4c85-b8a4-5d452e3143f1" />

### Manga

<img width="1552" height="900" alt="manga" src="https://github.com/user-attachments/assets/6b18089e-b562-4698-84c6-063081260970" />

### Books

<img width="1552" height="900" alt="books" src="https://github.com/user-attachments/assets/4c6644ce-47d5-4aca-ac28-4ac976b7dc4c" />

### YouTube

<img width="1552" height="900" alt="youtube" src="https://github.com/user-attachments/assets/18d1c5ac-ea93-406c-a0d9-7c926de3ec51" />

### PC Game Repacks

<img width="1552" height="900" alt="repacks" src="https://github.com/user-attachments/assets/d1190e39-ff07-47fe-bef4-bfc325cf043c" />

<img width="1552" height="900" alt="repacks upcoming" src="https://github.com/user-attachments/assets/905165d6-f7b2-47b1-98ad-33a6fd311cf8" />

<img width="1552" height="900" alt="repacks about" src="https://github.com/user-attachments/assets/3ea6c615-8bc7-4848-b9e0-7bc8fd02e6cc" />

### Minerva

<img width="1552" height="900" alt="minerva" src="https://github.com/user-attachments/assets/09982e83-df40-4684-919a-dafbed406249" />

### Downloads

<img width="1552" height="900" alt="downloads" src="https://github.com/user-attachments/assets/62f65f6d-30a8-43c2-9ac6-208ea461a89d" />

### The Black Hole Bay (TBHB)

<img width="1552" height="900" alt="tbhb" src="https://github.com/user-attachments/assets/88896fc3-d2a1-4ba7-9505-764747fff88b" />

<img width="1552" height="900" alt="tbhb search" src="https://github.com/user-attachments/assets/d0269d58-8ec7-4cc6-9952-092443151026" />

## Current Limitations

PiraChest is in beta. Here's what isn't ready yet:

* Debrid support is unfinished and needs testing.
* TBHB is currently the only integrated torrent aggregator.
* Some parts of the app are still rough or incomplete.

That's the honest version. I'd rather tell you what's missing than pretend everything is finished.

## Privacy

> [!IMPORTANT]
> **PiraChest itself collects no personal data and sends no telemetry.** No built-in analytics tracking what you do, no usage reports sent back to me. Your app activity isn't being secretly shipped off to the developer.

There is a difference between PiraChest itself and the services it connects to, though.

* External websites and services may log your IP address, requests, and other information needed to provide their services.
* Your ISP can see network activity and may be subject to local laws and data-retention requirements.
* Downloading or accessing something through PiraChest doesn't make that activity invisible.

> [!CAUTION]
> **PiraChest is not a VPN, proxy, or anonymity tool.** It does not hide you from your ISP, your government, or copyright enforcement. It does not protect you from copyright law, and it does not make illegal activity legal.
>
> Your connection is still your connection. Don't confuse an app that collects no telemetry with an app that makes you anonymous.

## AI-Assisted Development

This app has been AI-assisted using a local LLM (Qwen 3.6 35B) and other very limited free-tier AIs to help with the backend, stress testing, and polish. Without it, I probably wouldn't have gotten the torrent per-file downloading system working, and I would've shot myself dead.
tho things can break or introduce issues, that's why I don't rely on it a lot.

## Your Contribution is VERY welcome
Your contributions are needed and are very welcome no matter what or how. Contributions from localization (it's insanely easy, you just make a new JSON, change the name, and the app will pick it up automatically). I'm not proud of using AI-generated localizations for most of the app, I'm sorry and am planning to change that, but I need you, and also contributions such as donations, word of mouth, and all are welcome and appreciated.


## Support PiraChest

If you find PiraChest useful, consider supporting its development.

<table>
  <tr>
    <td align="center" width="33%">
      <strong>Bitcoin (BTC)</strong><br><br>
      <img src="https://github.com/user-attachments/assets/5d4220bc-2a6d-4eba-ac21-b92b10430380" width="140" alt="Bitcoin donation QR code"><br>
      <code>bc1qkghdq757u9lwntjr3029ljg3phwv9yffj926vv</code>
    </td>
    <td align="center" width="33%">
      <strong>Ethereum (ETH)</strong><br><br>
      <img src="https://github.com/user-attachments/assets/499a6be1-158a-434e-8727-93f3788ab8cc" width="140" alt="Ethereum donation QR code"><br>
      <code>0xD8e4d1408aF248B97C2cdCe85afbeD83e61Cc3f8</code>
    </td>
    <td align="center" width="33%">
      <strong>Litecoin (LTC)</strong><br><br>
      <img src="https://github.com/user-attachments/assets/ed9ed961-90dd-4a2d-8893-e49eaa45f5f7" width="140" alt="Litecoin donation QR code"><br>
      <code>Lb3qSpBgc8Bb1xAnBKpPvuCSEwFjMNeuPm</code>
    </td>
  </tr>
  <tr>
    <td align="center" width="33%">
      <strong>Solana (SOL)</strong><br><br>
      <img src="https://github.com/user-attachments/assets/0dec7f9c-4537-410b-8972-7d62be2e9240" width="140" alt="Solana donation QR code"><br>
      <code>Fe1JqgUTPkq45r7aSx9BYtz2nAbH6cPMSWztBJYu7Mc8</code>
    </td>
    <td align="center" width="33%">
      <strong>USD Coin (USDC)</strong><br><br>
      <img src="https://github.com/user-attachments/assets/ab47780b-b9cb-4e34-879b-3a104713d0ee" width="140" alt="USDC donation QR code"><br>
      <code>0xD8e4d1408aF248B97C2cdCe85afbeD83e61Cc3f8</code>
    </td>
    <td align="center" width="33%">
      <strong>Tether (USDT)</strong><br><br>
      <img src="https://github.com/user-attachments/assets/27570992-d974-42dc-82fc-79ea8be60f42" width="140" alt="USDT donation QR code"><br>
      <code>0xD8e4d1408aF248B97C2cdCe85afbeD83e61Cc3f8</code>
    </td>
  </tr>
</table>

**Please verify the cryptocurrency and network before sending.** USDC and USDT may use different networks, even when the receiving address is identical.

Donations are optional. You don't have to pay anything to use PiraChest.

## Credits

* **Logo:** [spicysaltysparty](https://www.reddit.com/user/spicysaltysparty/)
* **Torrent engine:** [libtorrent 2.1](https://www.libtorrent.org/)

## License

PiraChest uses the **[PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0)**. The `LICENSE` file is included in the repository.

You can use, modify, and share the project under the license terms. **Commercial use requires separate permission.**

> [!IMPORTANT]
> If you want to use PiraChest commercially, read the license and get permission first. Don't just assume it's fine.

## Disclaimer

PiraChest does not host, upload, or distribute copyrighted content itself. It provides tools that interact with third-party websites, sources, and services.

I'm not encouraging piracy or copyright infringement. You're responsible for what you access, download, and do with the software, and for following the laws that apply where you live.

> [!WARNING]
> PiraChest doesn't magically erase the law because you clicked a button in an app. Use your brain, check your local laws, and understand what you're doing.
>
> If you misuse the software, **that's your responsibility. Fuck you.**


## Project Stats

<p align="center">
  <img src="https://img.shields.io/github/stars/TheJustRun/PiraChest?style=for-the-badge&logo=github&label=Stars" />
  <img src="https://img.shields.io/github/forks/TheJustRun/PiraChest?style=for-the-badge&logo=git&label=Forks" />
  <img src="https://img.shields.io/github/downloads/TheJustRun/PiraChest/total?style=for-the-badge&logo=github&label=Downloads" />
</p>

<p align="center">
  <img src="https://api.star-history.com/svg?repos=TheJustRun/PiraChest&type=Date" width="100%" />
</p>
