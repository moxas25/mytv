# MyTV

Your own media server: films, shows and live IPTV channels in one app. It runs on your computer and you watch in the browser on any device in your home.

![Home in TV mode, with a big picture that follows the film you select](docs/tv.jpg)

- **Films and shows** from your own folders, a USB drive or a NAS, with posters, watchlist, collections and skip intro
- **Live TV** from your own IPTV subscription, with a guide, recording and reminders
- **Your phone as the remote**: scan a code and go
- **Everyone their own** history, favourites and colors

| | |
| --- | --- |
| ![Films and shows](docs/library.jpg) | ![TV guide](docs/guide.jpg) |
| ![Home on a computer](docs/home.jpg) | ![On a phone, and the phone as remote](docs/phone.jpg) |

The films in these pictures don't exist. MyTV comes without films, shows or channels; you add your own.

Choose how you want to run it:

- [On your computer](#on-your-computer): Windows, Linux or macOS, double-click and go
- [With Docker](#with-docker): on a server or NAS
- [On Kubernetes](#on-kubernetes)
- [As a TV box](#make-a-tv-box-of-a-mini-pc): a mini PC that only shows MyTV

## On your computer

1. Install [Python](https://www.python.org/downloads/) 3.10 or newer. In the Windows installer, tick **Add python.exe to PATH**.
2. Unzip this folder and double-click `start.bat` (Linux and macOS: `bash start.sh`). The first start downloads what it needs, including ffmpeg.
3. Open `http://localhost:8787` and make your account. The first account manages the server, so do this right away.
4. For your phone or TV, open the second address that the window shows, for example `http://192.168.1.20:8787`. If Windows asks about the firewall, allow **private networks**.

MyTV works as long as that window is open.

## With Docker

You need Docker with Compose, for example [Docker Desktop](https://www.docker.com/products/docker-desktop/) on Windows.

1. Open `compose.yaml` and put your own folders in it. On Windows that looks like `D:/Films:/media/films`.
2. In this folder, run:

        docker compose up -d

   The first time this builds the image, which takes a few minutes.
3. Open `http://localhost:8787`, or the address of the server with `:8787` behind it, and make your account right away: the first account manages the server.
4. In Settings, **Add a folder**, choose `/media/films` for films and `/media/shows` for shows.

To update, replace the files of MyTV, keep your `compose.yaml`, and run `docker compose up -d --build`. To see what happens: `docker compose logs -f`.

Without Compose:

    docker build -t mytv .
    docker run -d --name mytv --restart unless-stopped -p 8787:8787 -e TZ=Europe/Brussels -v mytv-data:/data -v /path/to/films:/media/films -v /path/to/shows:/media/shows mytv

| Setting | What it does |
| --- | --- |
| `/data` | Accounts, settings, shared files and recordings. Always keep this in a volume. A Docker volume works better than a Windows folder. |
| `/media` | Connect your films and shows here. Add `:ro` behind a folder that MyTV may only read. |
| `TZ` | Your time zone, for the TV guide and recordings |
| `MYTV_ADDRESS` | How other devices reach MyTV, for example `192.168.1.20:8787` or `https://tv.example.com`. Only needed when you open MyTV as `localhost` and want QR codes for phones. |

- MyTV runs as user 1000, not as root. On Linux, user 1000 must be able to read your films, and to write there if you want to move videos into those folders.
- Videos are converted by the processor. The mini PC functions (wifi, turning off, connecting a NAS from Settings) are not there; connect a NAS folder as a volume.

## On Kubernetes

1. Build the image and push it to your own registry:

        docker build -t registry.example.com/mytv:2.0.0 .
        docker push registry.example.com/mytv:2.0.0

   For a cluster with both Intel and ARM machines: `docker buildx build --platform linux/amd64,linux/arm64 -t registry.example.com/mytv:2.0.0 --push .`

   On one machine with k3s you can do without a registry: `docker save registry.example.com/mytv:2.0.0 | sudo k3s ctr images import -`
2. Open `kubernetes/mytv.yaml` and change the lines marked with `<--`: the image, the size of the storage, and where your films are.
3. Start it and look up the address:

        kubectl apply -f kubernetes/mytv.yaml
        kubectl -n mytv get pods,service

4. Open that address and make your account right away.

- Keep `replicas: 1`. Two copies can't share the database, and would both record.
- The file has an example for an Ingress with https at the bottom.
- Films are connected read-only. Remove `readOnly: true` if you want to move videos into those folders.
- To update, push an image with a new number, change it in the file and run `kubectl apply` again.

## Coming from Kijkkast

Until version 2 this program was called Kijkkast. Accounts, settings, what everyone watched and recordings come along. Close Kijkkast first.

- **On your computer**: unzip MyTV in a new folder, copy the folder `data` from the old one into it, and start MyTV.
- **With Docker**: put the old `data` folder next to `compose.yaml`, name it `old`, and run this before the first start:

        docker compose build
        docker compose run --rm --no-deps -u root --entrypoint sh -v ./old:/old:ro mytv -c "cp -r /old/. /data/ && chown -R 1000:1000 /data"
        docker compose up -d

  Your films have another path in the container. Add their folders in Settings again and remove the old ones; what you watched in them starts over.
- **TV box**: follow steps 4 and 5 of [Make a TV box](#make-a-tv-box-of-a-mini-pc). The installer takes everything over.

## Open it on other devices

The address for your phone, tablet and other computers is in the top right corner of every page, for example `192.168.1.30:8787`. Type it in the browser of the other device.

### A name instead of the IP address

Settings, **Address**: enter a name such as `tv.home`, and every page shows that name. MyTV checks whether the name leads to this computer.

- The name has to exist in your network first. In your router or DNS server (Pi-hole, AdGuard Home), add a local DNS record that points `tv.home` to the IP address of this computer. Also give the computer a fixed IP address there, or the name stops working when the address changes.
- Many computers already have a name like `my-pc.local`. If that works, Settings offers it with one button and you don't have to set anything up.
- You still type the port, as in `tv.home:8787`. To lose it, start MyTV with `--port 80` (with Docker: `"80:8787"` in `compose.yaml`), or put a reverse proxy in front of it. MyTV notices when the name works without a port.

## Add your films and shows

Settings, **Add a folder**. Use one folder for films and another for shows. Names like these work best:

    Films/Night Train (2021).mkv
    Shows/De Polder/Season 1/De Polder S01E02.mkv

Folders above that become **categories**, as many as you like:

    Films/Marvel/Iron Man 3 (2013).mkv                           Marvel
    Shows/Animated/Anime/Gurren Lagann/Gurren Lagann Episode 1.mkv   Animated, Anime
    Shows/Animated/Cartoon/Korra/Season 1/Korra S01E01.mkv           Animated, Cartoon

You choose them at the top of **Films & shows**, and categories with more than one title get a row on Home. A folder with the same name in films and in shows is one category. You can move files to another folder whenever you like: MyTV finds them again and keeps what everyone watched. Press **Look for new files** in Settings to see it right away.

**Films & shows** has everything together, with a filter for films, shows and genre. The big picture on Home shows titles from your own collection that you have not watched yet. With a free TMDB key (Settings, **Posters and descriptions**) you get real posters, large pictures, descriptions and genres; without one, MyTV uses a frame from the video.

Subtitles next to a video are picked up when the name starts the same: `Night Train (2021).nl.srt`. New files are found every half hour, or with **Look for new files**.

For posters, descriptions and episode names, make a free API key at [themoviedb.org](https://www.themoviedb.org/settings/api) and paste it in Settings.

### USB drives and a NAS

**Settings**, **USB and NAS** shows every USB drive that is plugged in. Press **Add films or shows** next to it and choose the folder, or **Add live TV** to take a list of channels (M3U file) from it. For a NAS, press **Connect a NAS**, enter its address (for example `192.168.1.20`) and the user name and password of the NAS, and choose a shared folder. The NAS must have SMB (Windows file sharing) switched on, version 2 or 3; nearly every NAS has.

- When a drive is unplugged or the NAS is off, its films stay in the list, with everyone's place in them. They play again as soon as it is back, and MyTV then looks for new files by itself.
- On a TV box, MyTV only reads USB drives and a NAS. You can pull out a USB drive at any time, but recordings and moved videos can't be saved on them.
- The password of the NAS is kept readable in the `data` folder, because MyTV has to sign in with it again. A user on the NAS that may only read the film folder is the safest choice.

## Add IPTV

Settings, **Add IPTV**. Use what your provider gave you:

- **M3U playlist**: an address or a file. The TV guide in the playlist is used by itself. The file can come from:
  - **This device**: the computer, phone or tablet where you have MyTV open.
  - **USB drive or folder**: a drive in the computer or TV box that runs MyTV, a NAS, or a folder there. MyTV keeps a copy, so you can take the drive out again.
  - **Your phone as the remote**: while **Add IPTV** is open on the TV, the remote on the phone shows **Choose the file**. In the channel list on the phone, **Add channels** always works. An administrator has to be signed in on the TV.
- **Xtream login**: server address, username and password. The guide comes along.

You can enter another XMLTV guide address if the provider has none. Channels and guide refresh twice a day. MyTV contains no channels; use a subscription or playlist that you may watch.

### Edit and merge lists

Press **Edit** next to a list in Settings:

- **Add more channels**: choose M3U files from this device, a USB drive or the phone that is the remote, or enter an address. MyTV checks every channel and skips the ones that are already in the list.
- **Merge other lists into this one**: tick the lists. You see how many of their channels are already there. Double channels go away, and favourites, reminders and recordings stay.
- **What is in it** shows what you put together. You can make a part a separate list again, or take it out.

Two channels are double when their address is the same, also when their names differ. A subscription with a login stays a separate list, because it has its own number of streams at once.

Two people on the same channel share one connection to the provider. Two people on different channels use two.

### Folders, categories and flags

- **Live TV**, **Folders**: one folder for every IPTV list you added in Settings. Open one to see its channels. An administrator can rename a folder with the pencil.
- **Live TV**, **Categories**: the groups that the provider made inside the lists, such as Sport or News.

An administrator can press the small flag on a folder to give it a flag; every channel in it shows that flag. A category can have its own flag, which then goes before the one of the folder. **Add flags by name** does it for every name with a country in it. Flags stay when a playlist refreshes.

### Satellite TV

MyTV has no satellite reception of its own, but it can show channels from a program that has, such as [Tvheadend](https://tvheadend.org) on Linux. You need a dish and a DVB-S2 tuner (USB, card or SAT>IP). Add the playlist address of that program with **Add IPTV**, for example `http://192.168.1.30:9981/playlist`, and `http://192.168.1.30:9981/xmltv/channels` as the TV guide address.

### Record

Only administrators record. Everyone can watch the recordings.

- From the guide: choose a programme, **Record**. It starts 2 minutes early and stops 5 minutes late.
- A whole show: choose one of its programmes in the guide, **Record every episode**. New episodes are planned as soon as they are in the guide, and move along when the guide changes. Repeats are skipped when the guide says which episode it is. Under **Recordings** you see the shows and can stop them.
- While watching: the round button at the bottom. Record this programme, or 30 minutes to 4 hours.
- Without a guide: **Live TV**, **Recordings**, **Record at a set time**.

Nobody has to watch, but the computer must be on and MyTV must be running. A PC that is asleep does not wake up for a recording; while recording, MyTV keeps it awake. After a crash or restart a recording goes on, with a gap.

A recording uses one connection to your provider. If you only have one, you can watch the channel that is being recorded, but no other channel. When a recording starts, it goes before someone who watches another channel. Settings shows how many streams the provider allows, and you can set it yourself.

An hour takes about 2 to 4 GB. Recordings are kept in `data/recordings`, on a TV box in `/srv/media/Recordings`. Settings can change that.

### Reminders

Choose a programme in the guide and press **Remind me**. A minute before it starts you get a message on every screen where MyTV is open and you are signed in, also in the middle of a film. **Watch** takes you to the channel. Your reminders are on top of the **Recordings** page.

## Share from your phone

Open **Share** on the TV or computer and scan the QR code with your phone (same wifi). A page opens where you choose photos, videos or music, and they show up on the TV. Only an administrator can open this code. No account is needed for sending with it; the code works for two hours and can only be used to send.

If the page does not open on the phone, choose **The page does not open** under the code, or allow Python on private networks in the Windows firewall.

The files are kept in `data/shared`. You can also put files in that folder yourself. Everyone with an account can see them.

To keep a shared video as a film or an episode, an administrator presses **Move** under it, chooses the folder and checks the name. MyTV puts the file in that folder with the right name and looks up the poster. It works for recordings too.

## Make it yours

Settings, **This screen**. These choices belong to the TV, computer or phone you are looking at:

- **Layout**: the menu on top, or **TV mode** with icons on the left and a big picture that follows the film you select. TV mode needs a wide screen; a phone keeps its own menu.
- **When it turns on**: start on Home, or on **Live TV** with the channel you watched last. **Back** then shows the channel list.
- **Ask who is watching when it turns on** (TV box only): everyone picks their own name first. Someone who has not used this screen before enters their password once. When this is off, the TV box starts with the person under **Starts with**.

Settings, **Colors**: black with blue is the default. Choose another ready-made look, or **Custom** to mix any background and accent. That works with a remote too. Colors and your picture belong to you, so you see them on every screen where you sign in.

### Administrators and other people

| | Administrator | Everyone else |
| --- | --- | --- |
| Watch everything, favourites, watchlist, history, reminders | Yes | Yes, their own |
| Collections | Their own | Their own |
| Colors, screensaver, picture, password, layout of a screen | Their own | Their own |
| Folders, IPTV, drives, address, people, keys | Yes | No |
| Posters, titles, folder names and flags | Yes | No |
| Record, share files, find subtitles, delete | Yes | No, but they can watch what is there |

You choose this when you add someone in Settings, **People**.

### Signing in

The very first time, you make the administrator account. After that, every computer and tablet shows the sign in page when you open MyTV. A phone first asks if you want to watch or use it as the remote, and stays signed in when you leave **Keep me signed in** ticked. Turn that off on a phone that others use too. On other devices, reloading the page does not ask again, half an hour away from MyTV does. A phone that is connected as the remote keeps working as the remote.

The TV box itself stays signed in. For another screen that you use as a TV, such as a PC on a projector, tick **This is my TV** when you sign in, or later in Settings, **This screen**. It then stays signed in too, also after standby or a restart.

Anyone at the TV box can choose a person who is let in without a password there. Turn that off for the administrator if children use the TV.

### Forgot your password

On the computer that MyTV runs on, you can choose a new password without knowing the old one. MyTV can stay on. It asks whose password it is, and everyone signed in with that account has to sign in again.

- **TV box**: `sudo mytv-password`, over SSH or on the Linux screen (Ctrl+Alt+F2).
- **Windows**: open PowerShell in the MyTV folder and type `.\start.bat --password`.
- **Linux and macOS**: `bash start.sh --password`
- **Docker**: `docker compose exec mytv python run.py --password`

`sudo` asks for the password of your Linux account, the one you chose when you installed Debian. That is another password than the one of MyTV, so keep it somewhere safe.

## Your own posters and banners

Open a film or show and choose **Edit** (administrators only). For the poster and the banner you can **Upload** a picture or paste a **Link** to one. MyTV saves a copy, so it keeps working when the link disappears. Your picture always goes before the one from TMDB, also after MyTV looks things up again. **Remove** brings the other one back. The banner is the big picture behind the title, on Home and in TV mode.

The title and year are in the same place, for when TMDB found the wrong film.

## Watchlist and collections

- **Watchlist** on the page of a film or show keeps it for later. The list is on Home and in **Films & shows**, and everyone has their own.
- **Collections** are films and shows that you put together, such as "Ramadan evenings". Make them in **Films & shows**, **Collections**, or with **More** on the page of a film. Everyone has their own, and nobody else sees them.

## Subtitles

MyTV uses subtitles inside the video and files next to it. For everything else there is **Find subtitles**, in the player (the button with the lines) or under **More** on the page of a film or episode. It searches on OpenSubtitles.com:

1. Make a free account on [opensubtitles.com](https://www.opensubtitles.com/consumers) and choose **New consumer** there to get a key.
2. Paste the key in Settings, **Subtitles**. Your user name and password are not needed, but give you more downloads per day. Like your IPTV login they are kept readable in the `data` folder.

Results marked "Made for this file" fit best. When the text comes too early or too late, choose **Size, color and timing** in the player.

The size, color and background belong to the screen you are looking at. You can also change them in Settings, **This screen**.

## Keep watching in a corner

Press the button next to **Full screen** in the player (or the key `i`) and the film or channel goes on in a corner while you look around. Point at it to pause, close or make it big again. With a remote, go right until you reach it, or press **Back** on Home to make it big again. The next episode starts in the corner too.

## Sleep timer and screensaver

- **Sleep timer**: in the player, the same button as subtitles. Stop after 30, 60 or 90 minutes, or after this film or episode. A minute before the end you can add 30 minutes. After that the screen stays dark until you touch something.
- **Screensaver**: after 5 minutes without anyone touching anything, MyTV shows pictures with a clock. In Settings, **Screensaver**, you choose the banners of your films and shows, your own pictures, or both, and see a preview. **Upload pictures** works from a phone too: they are only for you, and show up on every screen where you sign in. On phones the screensaver itself is off.

## Watching shows

- **Continue watching** on Home has what you watched last at the front: the episode you were in, or the next one. Point at a card and press the cross to remove it, or use the button on the page of the show. It comes back when you watch it again.
- **New episodes** shows episodes that were added to shows you are watching or made a favourite.
- **Next episode**: near the end you see which one is next and when it starts. Choose **Stop after this one** if you want to stop there. After 4 episodes in a row that nobody touched, MyTV asks if you are still watching.
- **Skip intro**: MyTV finds the opening by comparing the sound of the episodes in a season, so it needs at least two of them. The first time you play a season this can take a minute. Chapters named "Intro" in the file are used too.
- **Languages**: the sound track and subtitles you choose while watching an episode are remembered for that show, for each person.
- **Missing episodes**: with a TMDB key, the page of a show can list the episodes you don't have, and tells when the next one comes out.
- **History** is in the menu under your name.

Skipping intros by itself and the question if you are still watching can be changed in Settings, **This screen**.

## Your phone as the remote

On a phone, MyTV starts with a choice: **Watch here** or **Use as remote**. The next time it opens where you were. To change: **Watch here** at the top of the remote, or **Use as remote** in the menu under your name.

1. Choose **Use as remote**, then **Sign in**. You see the screens on your network that have MyTV open, with their IP address.
2. Tap your screen. It shows a code in the corner for a minute, also in the middle of a film. Type that code on your phone. A screen where you are signed in with the same name connects right away, without a code.

Guests don't need an account, but they don't see the list. They choose **Use as remote**, then **Guest**, and type a PIN. To show that PIN, choose the remote in the top right corner of the TV or computer (in TV mode with only arrow keys, it is under your name in the menu) and let them type it, or scan the code with the camera of the phone.

Your phone now has arrows, OK, Back, volume, play and pause, 10 seconds back and forward, and channel up and down. During live TV, the arrows move along the buttons on the screen. When a film plays, you can drag the time bar. Press **OK** on a text field, and you can type it on your phone.

- **One screen only.** A code belongs to the screen that shows it. It works once and for 10 minutes, so you never control someone else's TV by accident. More phones can control the same screen: choose the remote again, then **Another phone**.
- **Guests only when you want it.** Someone without an account can't see your screens or make a code appear. They need the code that you open on the TV. A phone can do everything that the person signed in on that screen can do, like any other remote.
- **It stays connected.** Lock your phone, close the page, restart MyTV or the computer: open MyTV on the phone and the remote is there again. Only **Disconnect**, on the phone or on the screen, ends it. A phone that was not used for 30 days is forgotten.
- **Lost it anyway?** You never need the TV itself to get back: choose your screen on the phone again. A guest without an account needs a new code from the TV. A screen that has a working remote at that moment does not show a code when someone else asks.
- **Channels** (or **Live TV**) shows the channel list on the phone, with what is on now. Scroll, choose a category or your favourites, and tap a channel: the TV switches while the list stays open. **Ch** up and down go on in the list you chose from.
- **Keyboard** opens the keyboard of your phone. What you type goes into the field that is selected on the screen, for example your name and password. When there is no field, it searches.
- **Minimize** and **Full screen** are at the bottom. **Full screen** turns it on and off, and stays on when you go back to Home. A browser only allows this after a real key press on the computer. When the browser runs on the Windows computer that MyTV runs on, MyTV presses a key there for you. On another computer, it goes full screen at the first click or key there.

## With a remote control

On a TV box, everything works with the arrows, OK and Back of a remote or small keyboard. When you have to type, a keyboard appears on the screen; on the Search page it stands next to the results, also on a PC. There you can search only films, only shows or only live TV. For another screen, such as a smart TV or a PC behind the TV, turn on **Use this screen with a remote** in Settings, under **This screen**.

While a film plays, **down** goes to the buttons (subtitles, sound, quality) and **up** back to the picture. While you watch a channel, up and down change the channel and **OK** goes to the buttons.

## Keys in the player

| Key | What it does |
| --- | --- |
| Space or Enter | Play, pause |
| Left, Right | 10 seconds back or forward |
| Up, Down | Previous or next channel; volume for films |
| F, M, N, Esc | Full screen, sound, next episode, back |

## Make a TV box of a mini PC

A mini PC that turns on, starts MyTV full screen and shows nothing else. This erases the mini PC.

1. Download the "netinst" image of [Debian 13](https://www.debian.org/distrib/netinst) (amd64) and write it to a USB stick, for example with Rufus. Start the mini PC from the stick.
2. In the installer, choose your own keyboard and leave the **root password empty**, so your account can manage the computer. At **Software selection**, turn every desktop off and leave **SSH server** and **standard system utilities** on.
3. Log in on the mini PC and type `ip a` to see its address, for example 192.168.1.30.
4. Type this on the mini PC, or from your own computer after `ssh mo@192.168.1.30` (use your own name and address):

        sudo apt install -y git
        git clone https://github.com/moxas25/mytv
        sudo bash mytv/box/install.sh
        sudo reboot

   With an AMD processor, also run `sudo apt install -y firmware-amd-graphics` before the restart.

What you get:

- The server and the picture start by themselves, and start again within seconds after a crash. When something freezes, that takes a minute or two.
- **Turn off** and **Restart** are in the menu on the TV. An administrator can also do it from a phone, in Settings.
- **Wifi** is in Settings, and on the sign-in screen, so you can always get online.
- Films go in `/srv/media/Films` and shows in `/srv/media/Shows`. Add those folders in Settings.
- The sound leaves the box at full strength. You set how loud it is with the remote of the TV, or with the volume buttons in MyTV.
- Anyone at the TV can turn it off and change the wifi, also without signing in.
- Ctrl+Alt+F2 gives the ordinary Linux screen, Ctrl+Alt+F1 goes back.

To update, type this in the `mytv` folder on the mini PC. Films, accounts and settings stay.

        git pull
        sudo bash box/install.sh
        sudo reboot

### The sound is too soft

1. Check the volume of the TV, and the volume in MyTV: play something and hold **+** on the phone remote.
2. TV boxes installed before version 2.18.1 start at a very low volume. Turn the TV down first, because this gets much louder. Then update as above, or type this on the mini PC while MyTV is on the TV. It works right away and stays that way after a restart:

        sudo -u mytv XDG_RUNTIME_DIR=/run/user/$(id -u mytv) wpctl set-volume @DEFAULT_AUDIO_SINK@ 100%

A volume that you set with this command stays when you update MyTV. For a lower one, use for example `70%`.

### Other help

Forgot your MyTV password? Type `sudo mytv-password`. To see what happened after a problem: `journalctl -u mytv -u mytv-screen`.

Turning off, restarting and wifi are not there on an ordinary computer, so nobody can shut down your PC from a phone.

## Good to know

- Videos your browser can play are sent as they are. Others are converted while you watch, with your graphics card when possible. Settings shows which one is used.
- Subtitles that are pictures (PGS, VobSub) are not supported.
- Not in this version: music, Chromecast, and films or series from an IPTV provider.
- The app has no https. Use it on your home network, or from outside through a VPN such as Tailscale or WireGuard. Don't open its port to the internet.
- Everything MyTV knows is in the `data` folder: accounts, what you watched, and your IPTV login, which is stored readable. Don't share that folder. To update, replace the other files and keep `data`.

## Options

    start.bat --port 9000          another port
    start.bat --host 127.0.0.1     only this computer

`MYTV_DATA` sets another data folder, `MYTV_FFMPEG` another ffmpeg. You can move the data folder to another place or computer; MyTV finds its own files again.

## Support MyTV

MyTV is free to use. If you like it, you can [sponsor it on GitHub](https://github.com/sponsors/moxas25).

## For developers

Python with FastAPI and SQLite in `mytv/`, plain JavaScript without a build step in `web/`. The container is made by `Dockerfile`, the TV box by `box/install.sh`.

    python -m unittest discover tests     tests for names, playlists and guides
    python tests/fake_iptv.py             a pretend IPTV provider with test channels (needs ffmpeg)

## License

Copyright (C) 2026 moxas25

MyTV is free software: you can use it, share it and change it under the terms of the [GNU Affero General Public License, version 3](LICENSE). If you share a changed version, or let other people use it over a network, you have to give them the source code of your version too. MyTV comes without any warranty.

Includes hls.js (Apache 2.0), flag-icons (MIT) and the Archivo typeface (OFL); licences are in `web/vendor`.
