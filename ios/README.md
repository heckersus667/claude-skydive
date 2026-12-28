# Skydive as an iPhone app

A small app with its own icon. It opens the page of your hub in full screen. It also has the demo inside, which needs no hub.

It is not in the App Store. The file `Skydive.ipa` has **no signature**, and iPhones only start signed apps. An installer such as
Scarlet or SideStore signs it on the way.

## With Scarlet

1. Get `Skydive.ipa`: on GitHub open **Actions**, then **iPhone app**, then the newest run with a green tick. At the bottom, under
   **Artifacts**, tap **Skydive-ipa**. You have to be signed in to GitHub. The download is a zip. Tap it in the Files app to unpack it.
2. Open Scarlet and import `Skydive.ipa` there, or hold the file in the Files app, tap **Share** and choose Scarlet. The names in
   Scarlet can differ, this was not tried with Scarlet itself.
3. Open Skydive. If iOS says that the developer is not trusted: **Settings → General → VPN & Device Management**, and trust it there.

### Good to know about Scarlet

- Free installers like this usually sign with company certificates that Apple can block at any time. Then the app no longer opens until
  it is signed again.
- Whoever signs an app could also change it, and you type the password of your hub into this one. The safest way needs no installer:
  open your hub in Safari, tap **Share**, then **Add to Home Screen**. It is the same page.
- SideStore signs with your own Apple account instead. It usually needs a computer once, and a refresh every 7 days.

## What the app does and does not do

- It talks only to the hub whose address you enter. Links to other places open in Safari.
- It accepts `https`, and `http` only in your own network, because your password would be readable on the way otherwise.
- It asks for no camera, microphone, contacts or photos.
- It cannot tap inside other apps. iOS allows that to no app. The hub does that work.
- There are no notifications when the app is closed.

## Build it

`ios/build.sh device` on a Mac with Xcode, or let GitHub do it: `.github/workflows/iphone-app.yml`. There is no Xcode project.
The page comes from `skydive/gui`, the pictures of the demo from `phone/demo`.
