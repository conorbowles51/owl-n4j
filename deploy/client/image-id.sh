# image_id <name>: what an image is made of, the same on every Docker version. Docker's own image id is not: it depends
# on how that machine's Docker stores images.
image_id(){
  docker image inspect --format '{{range .RootFS.Layers}}{{.}} {{end}}|{{range .Config.Env}}{{.}} {{end}}|{{range .Config.Entrypoint}}{{.}} {{end}}|{{range .Config.Cmd}}{{.}} {{end}}|{{.Config.WorkingDir}}|{{.Config.User}}' "$1" 2>/dev/null | sha256sum | cut -c1-64
}
