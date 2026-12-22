# Watch 6 compatibility: rotary haptics

On Android 14/15 watches without the optional Google Wear input class
`com.google.wear.input.WearHapticFeedbackConstants`, opening a list with Wear
Compose 1.7.2's default rotary configuration can throw a class-loading error.
This can happen when swiping to Chat, Agents or Settings, before the user turns
the crown. All ten TransformingLazyColumn call sites now use a capability check
and disable **only rotary haptic feedback** when the provider is absent. Touch
scrolling, rotary scrolling and normal feedback on supported Wear OS devices
remain enabled. API 36+ uses the platform's scroll feedback instead.

## Build and test without replacing the installed app

From `apps/watch` with JDK 21 and Android SDK 37 configured:

```sh
./gradlew testDebugUnitTest lintRelease
./gradlew assembleRelease -PbittyWatch6Test=true
```

The second command builds `app/build/outputs/apk/release/app-release.apk` with a
separate application ID (`cool.bitty.watch.watch6test`), so it can coexist with
the original. Pair it independently using the server's console and a new code.
Do not uninstall the existing app or attempt to replace it with a differently
signed APK; signing keys and encrypted local credentials are not transferable.
The test build's manual pairing screen works independently of ADB provisioning.

Physical acceptance: open the test app; swipe left and right between face,
Chat, Agents and Settings; scroll each list with touch and crown; open and back
out of nested settings; verify a text request, an agent notification and one
approval; repeat after sleep/wake. Check `logcat -b crash -d` for a fresh
`ClassNotFoundException` or `NoClassDefFoundError`. Right-swipe dismissal from
the face remains the original app's intended behavior.
