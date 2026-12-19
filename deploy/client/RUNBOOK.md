# Installing Loupe and the triage tool, and the first case

We do the install from far away, over SSH. The client is at the machine for three things: giving the activation code,
connecting the evidence drives through the write-blocker, and reading the results. Work from top to bottom. Each step
says who does it, what to type, what you see when it works, and what to do when it does not.

**Three rules**

1. **No evidence drive touches this machine before step 5.** Linux desktops open a plugged-in drive by themselves, and
   that changes it. Step 3 turns this off.
2. **When a step stops, read its last lines.** They name the problem and the next action. Every command here can be
   run again: it does only what is missing.
3. **Case data stays on the machine.** Over SSH we start commands and read their progress. From step 5 on, only the
   person at the machine opens reports, files or Loupe itself, and nothing is copied out.

| Step | Who | Time |
|---|---|---|
| 0. Before the day: the way in, and the download | us | by its line: 26 GB takes 35 minutes at 100 Mbit a second, 6 hours at 10 (calculated) |
| 1. Check the machine | us | 2 minutes |
| 2. Fix what it names | both | depends |
| 3. Install | us, the client gives the code | about an hour on our busy test server; the AMD driver, if missing, adds a restart |
| 4. Try it on the practice evidence | us, then the client looks | up to 2 hours and a half (estimate, not measured on these cards) |
| 5. Copy the drives | the client connects, we start | about 2 hours per TB on a fast hard disk (estimate, not measured) |
| 6. Triage | we start it | depends on the files; step 4 prints this machine's speed |
| 7. Look at the results | the client | |
| 8. Import into Loupe | we make the bundle, the client imports | |

## 0. Before the day

**The client has ready:** Ubuntu 24.04 with its updates, ROCm, Ollama with the models, an SSH login for us with
administrator rights, a hardware write-blocker, and a notebook for who handled which drive and when. The machine stays
on, with automatic sleep turned off in its power settings.

**We have ready:** the signed package on our server, port 8444 open there, and the activation code.

**The window that survives a lost connection.** Ubuntu comes without the two tools the next steps use, so once:

```
sudo apt update && sudo apt install -y tmux curl
```

After each SSH login, the first command is:

```
tmux new -A -s loupe
```

Everything else is typed inside it. When the connection drops, the work goes on. Log in again and type the same line:
the window is back as it was. To leave it on purpose, press Ctrl+B,
then D.

**The download.** On our server, give the link:

```
sudo python3 deploy/client/send_package.py PACKAGE-FOLDER --address OUR-ADDRESS
```

It prints one line. Type that line on the client's machine, inside the `tmux` window, in a folder with room for the
package. It checks our signature first, then fetches the files one by one and checks each against the signed list.

**It works when** it says `The package is complete`. The link then stops working.

**The connection breaks:** it goes on by itself, from where it was.

**`the link no longer works`:** the days are over, our side was stopped, or the machine has a new internet address.
Give a new link and type the new line in the same folder. What has arrived is kept.

**`The answer did not come from us`, or `not signed by us`:** stop. Something stands between the two machines.

Start this at least two days before, so that a slow line is no problem on the day.

## 1. Check the machine

```
cd loupe-install
```

```
sudo bash preflight.sh --evidence-gb 4000
```

Put the total size of the drives to be copied, in GB, in place of 4000. This changes nothing on the machine.

**It works when** the last lines say `READY`. Lines marked `CHECK` are things to know; most are solved by the install.

**`NOT READY`:** fix each line marked `STOP`, using the words under it, and run it again.

## 2. Fix what it names

| It says | Do this |
|---|---|
| Linux version | The install needs Ubuntu 24.04. Do not go on with another version. |
| ROCm sees 1 of 2 cards, or none | See *A card is missing* below. |
| Not enough space | Use a larger disk: add `--data /path/on/that/disk` to the commands of steps 1 and 3. The other commands then know it. |
| Model not here, or part of it is missing | `ollama pull NAME`, with the name it printed. |
| Another version of a model | Stop. The results were tested with the version in the list; decide with the developers first. |
| Does not reach the activation server | A firewall blocks it. The client lets it through, or connects the machine to another network. |

## 3. Install

```
sudo bash install.sh
```

It checks that every file in the folder is the one we made, prepares the machine, loads the programs, finds the
models, and asks for the **activation code**, which the client reads to us or types. It stops the machine's own Ollama
service, because Loupe runs the same models itself, one set per card.

First compare the key it prints (`Signed with key ...`) with this one: `60741c8d24621cfa`. If they differ, stop.

**It works when** the last line says `FINISHED`. Above it are the licence number and its end date, the address of
Loupe, and the administrator's password. It is shown once and kept nowhere. Read it to the client by telephone, and
have them change it at the first sign-in, under **Settings**, then **Security**.

**`only N% is on the graphics card`:** that model is too large with the text window it has, and would be many times slower.
In `/opt/loupe/models.rocm.json`, halve the number after `"context"` for the model it names, then `sudo loupe start` and
`sudo loupe health --ask`. The line must then say `wholly on the graphics card`.

**`RESTART this machine now`:** `sudo reboot`. Log in again after two minutes, start the `tmux` window, go to the folder and
run the same command.

**`STOPPED at step ...`:** the words after it say what to fix. Then run the same command again.

## 4. Try it on the practice evidence

The install ends with this test. To run it again:

```
sudo bash install.sh --only test
```

It triages two small invented drives, imports the result into a case called *Practice*, and counts how many of the
planted items it found. It prints the speed of each model on this machine.

While Loupe reads the files it says `reading:` once a minute, for two hours at most. Files still waiting then are read
afterwards, and the test does not fail for them.

**It works when** it says `PASSED`. The client then opens Loupe in a browser on the machine, at the address the install
printed, signs in, and opens *Practice*. Under **Evidence**, click a file: **From triage** shows the drive, the path and
why it was picked.

We can look at the practice case too, through our SSH connection: log in with `ssh -L 8080:127.0.0.1:8080 -L
8090:127.0.0.1:8090`, then open `http://127.0.0.1:8080`. This is for the practice case. Log in without it from step 5 on.

**`NOT PASSED`:** do not start on the real drives. The report it names holds practice data only, so it may leave the
machine.

## 5. Copy the drives

Work only on copies. For each drive:

1. The client writes down the drive's make, serial number and condition, and who handed it over.
2. The client connects it **through the write-blocker** and tells us its make and size.
3. We find its name by that size and make:

   ```
   sudo bash image-drive.sh --list
   ```

4. We copy it. Give it a short plain name, with no person's name in it:

   ```
   sudo bash image-drive.sh /dev/sdX laptop --examiner INITIALS
   ```

**It works when** it says `Copied and checked`. The client writes the printed hash in the notebook, unplugs the drive, and
puts it away. The copy is in `/var/lib/loupe/evidence-images`.

**It stops and says the drive is in use:** the machine opened it. Unplug it and write down the time. It may have been
changed, and the attorney needs to know.

**A drive does not read:** unplug it. Do not try again and again; a failing drive gets worse. A data recovery
laboratory can read what this machine cannot.

## 6. Triage

The client writes the brief first, in a file on the machine: one paragraph with the people, places, times and claims. The brief sets
the order of the results. It never hides a file: what speaks against it and what lies outside it come back in their own
groups.

The practice brief, `practice/briefs/accurate.yaml` in the install folder, shows the layout. Copy it and change the words.

```
sudo loupe-triage run first --brief brief.yaml laptop phone
```

`first` is the name of this run. `laptop` and `phone` are the names the copies got in step 5. Use as many as there are.

Leave it running in the `tmux` window; it can take days on large drives. To stop it, press Ctrl+C. The same command goes
on where it was.

**It works when** the last line gives the address of the report.

**`this run is still going`:** the window was closed but the work was not. The message gives the command to watch it.

**If it stops and says a copy has changed:** do not use that run. Copy the drive again.

## 7. Look at the results

The client opens the report's address, `http://127.0.0.1:8090/report/review.html`, in a browser on the machine. It works
with no internet, and no other machine can open it. The first lines account for every file on the drives:
the counts per reason add up to the total.

Everything a model wrote is a suggestion to check, not a finding. Look at the file itself before relying on it.

To look around a whole drive by hand, the client types `autopsy-cases` in a terminal on the machine's own desktop, or
opens **Autopsy** from the applications menu. The drive copies are under `/evidence` there and cannot be changed. It opens
in a minute or two.

## 8. Import into Loupe

The client chooses files in the report and saves the selection, which lands in the browser's download folder:

```
sudo loupe-triage send first --pick /home/NAME/Downloads/selection.json
```

Or take the first files of each group:

```
sudo loupe-triage send first --top 200
```

Run it again with another choice at any time. Files already in the case are not added twice.

Then the client, in Loupe:

1. Open the case, or make one, and go to **Evidence**.
2. Choose **Upload**, then **From triage**, then **Import** beside the bundle.

**It works when** it says `Finished`. The files are then read in triage order, the highest first, and you can start on
those while the rest are read.

**Refused files** are listed with the reason. A refused file has changed since triage, or is missing from the bundle.
Make the bundle again and import it: files already in the case are not added twice.

**`Stopped`:** choose **Continue**.

## When something is wrong

**A card is missing.** Run `lspci -d 1002:`. Two large cards should be listed. If one is not, turn the machine off and
check its seat and its power cables. If both are listed but `rocminfo` shows fewer, run
`sudo usermod -aG render,video $USER`, sign out and in, and look again. If that does not help, restart.

**Speech is not on the card.** `sudo loupe health` names the device speech runs on. `llvmpipe` means the processors:
speech would take many times longer. The speech program counts the cards in its own order. Add the line `SPEECH_CARD=0` to
`/opt/loupe/.env`, then run `sudo loupe start` and `sudo loupe health`. If the line still does not say `on the graphics card`,
try `SPEECH_CARD=2`. *Whisper found no graphics card*: see *A card is missing* above.

**Loupe says it is locked.** It says why; `sudo loupe licence status` shows the dates and the offline time left. *Could not renew since ...*: connect the machine to the internet and wait a
few minutes. *The licence ended*: a new one is needed; the case files are untouched. *This licence belongs to another machine*: the
licence was moved, or the machine's main parts were changed.

**Loupe does not open.** `sudo loupe start`, then `sudo loupe health`. The last command names the part that does not answer.

**The disk is full.** Imports and triage stop by themselves and can be continued. Free some space elsewhere on the disk. Delete
nothing in `/var/lib/loupe` by hand.

**The SSH connection drops.** Nothing is lost. Log in again and type `tmux new -A -s loupe`.

**The machine restarts.** Loupe starts by itself. A download, an install step, a drive copy or a triage run that was
under way is started again with the same command. A drive copy starts from the beginning; the others go on.

**What may leave the machine.** `/var/log/loupe-install.log`, the preflight report and the practice report. They hold no
case data. Never a drive copy, a triage report, a screenshot of a case, or the output of steps 5 to 8.
