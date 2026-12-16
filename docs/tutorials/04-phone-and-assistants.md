# 4. On your phone, and in ChatGPT or Claude

The Mac reads sources and generates pages, scripts and audio. An optional cloud copy lets you
read and listen while the Mac sleeps.

## The always-awake copy (optional)

`deploy/cloudflare` runs the same edition in a Cloudflare container. Its records are saved to
storage every five minutes. It syncs with the Mac: material generated from your files flows
up, and notes and listening activity flow back. It has no model API credential of its own.

Deploying it needs your own Cloudflare account. Follow
[deploy/cloudflare/README.md](../../deploy/cloudflare/README.md), then connect the Mac:

```sh
./scripts/mcp.sh setup sync https://vademecum-seat.<you>.workers.dev
```

Deploy the lite branch to make a cloud copy run lite. Changing a local Git branch does not
update an already running cloud deployment.

## The web app on the phone

Open the copy's address in Safari, sign in with your passphrase, then choose **Share → Add to
Home Screen**. When a newer version has been deployed, the app reloads when you return to it,
as long as you have nothing typed.

## ChatGPT and Claude

Connect the copy's MCP address, `https://<address>/mcp`, using your assistant's connector
settings. Approve the connection with the passphrase. For example, ask:

> Find my Vademecum encyclopedia page about heart failure.

> Create a Vademecum podcast about the approach to hyponatraemia.

The assistant can read your sources and pages and use the retained generation tools. Tool
results enter that assistant conversation under the service's own terms. If it offers old
study tools after an upgrade, refresh its connector tool list.

## While the Mac is asleep

Read encyclopedia pages and notes and listen to podcast episodes already voiced. Generation
that needs the Mac waits until it wakes. A connected chat assistant can still do the supported
host-driven work through its own conversation.

Next: [From encyclopedia pages to a podcast](05-page-to-podcast.md).
