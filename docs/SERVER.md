# RoleRadar on a server that is always on

Status: prepared and tested on a Mac, in Linux for ARM processors. Nothing is online, and it has not been tried on Oracle yet.

The server runs the same app as your computer. It searches, applies and reads email even when your computer is off. Forms that
need you open on a page of RoleRadar, because a server has no screen.

**Only one copy may run.** Two copies could apply to the same job twice, so the copy on your computer is turned off first.

**It has no password.** You open it through a private connection (SSH), at the same `localhost:8000` address as now. Never make
port 8000 public.

## 1. Create the server

You do this yourself, on [Oracle's website](https://www.oracle.com/cloud/free/). Do not share passwords or card details with anyone.

- **Home region:** choose it carefully, because the free server must be in it.
- **Shape:** `VM.Standard.A1.Flex` with 1 OCPU and 2 GB of memory. A bigger one is free too, but Oracle may take back servers that
  look idle, and one sign of that is using less than 20% of the memory.
- **System:** Ubuntu 24.04.
- **SSH key:** let Oracle make one, and keep the private key file on your computer only.
- **Network:** leave everything closed except SSH (port 22).

In the steps below, `SERVER` stands for `ubuntu@` and the address of your server. Add `-i` and the key file to `ssh` and `scp` if
the key is not in `~/.ssh`.

## 2. Prepare the server

On the server. The second line adds 2 GB of spare memory on the disk, for when Chrome needs more.

```bash
sudo apt-get update && sudo apt-get install -y docker.io && sudo usermod -aG docker $USER
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile && echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

Log out and in again after this.

## 3. Build the app there

On your computer, in the project's folder:

```bash
uv run python scripts/build_release.py
ssh SERVER mkdir -p roleradar
scp dist/release/* SERVER:roleradar/
ssh SERVER docker build -t roleradar roleradar
```

## 4. Move your data

On your computer. This stops the app there, and keeps its data as a copy.

```bash
uv run roleradar at-login off
uv run roleradar stop
COPYFILE_DISABLE=1 tar -C data --no-xattrs --exclude './running.db*' --exclude ./port.txt --exclude ./cache -cf - . | ssh SERVER "docker run --rm -i --user root -v roleradar-data:/data --entrypoint sh roleradar -c 'tar -xf - -C /data && chown -R app:app /data && chmod 700 /data'"
```

Your resume, answers and Gmail permission are then on the server too. Anyone who can open the server can read them.

## 5. Start it

```bash
ssh SERVER docker run -d --name roleradar --restart unless-stopped --stop-timeout 120 -p 127.0.0.1:8000:8000 -v roleradar-data:/data -e TZ=Asia/Kolkata roleradar
```

It starts again by itself after a crash or when the server restarts. `127.0.0.1` in this line keeps it off the internet.

## 6. Open it

Leave this running on your computer, then open <http://localhost:8000>:

```bash
ssh -N -L 8000:localhost:8000 SERVER
```

Closing it only closes your view. The agent goes on.

## Forms

"Open filled-in form" works as before. Then press **Go to the form**. You see Chrome as it runs on the server, and use it with
your own mouse and keyboard. Copy and paste work once your browser allows the clipboard for this page. **Finish later** closes the
form and keeps what you typed.

## Updating

Repeat step 3, then:

```bash
ssh SERVER docker rm -f roleradar
```

Then repeat step 5. The data is kept. Do this about once a month even without a new version, and add `--pull --no-cache` to
`docker build`, because that also updates Chrome and Linux.

## Going back to your computer

Stop the server's copy, copy its data back into `data`, and only then start the app on your computer:

```bash
ssh SERVER docker stop roleradar
mkdir data-from-server
ssh SERVER "docker run --rm -v roleradar-data:/data --entrypoint tar roleradar -C /data -cf - ." | tar -C data-from-server -xf -
```

## What was tested, and what was not

| Tested on a Mac, in Linux for ARM | Not tested |
|---|---|
| All general and form tests, with Chrome 159 | Oracle's own servers, and whether one is free in your region |
| A form filled in, finished on the page and sent to a made-up site | Docker itself. The package was built and run with Apple's `container` tool |
| Moving made-up data to it, with 1 processor and 2 GB of memory | Processors from Intel or AMD |
| A real job search with a made-up resume: 2 minutes 21 seconds, with the app using about 620 MB at its peak | How job sites treat a server's address. Some may show more bot checks |
| The data after a stop and a new start | Gmail on the server |
