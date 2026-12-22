import java.awt.Color
import java.awt.RenderingHints
import java.awt.geom.Ellipse2D
import java.awt.geom.RoundRectangle2D
import java.awt.image.BufferedImage
import javax.imageio.ImageIO

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
}

val watch6Test = providers.gradleProperty("bittyWatch6Test").map { it.toBoolean() }.orElse(false)
val watch6Cn = providers.gradleProperty("bittyWatch6Cn").map { it.toBoolean() }.orElse(false)
val watch6Bg = providers.gradleProperty("bittyWatch6Bg").map { it.toBoolean() }.orElse(false)

android {
    namespace = "cool.bitty.watch"
    compileSdk = 37

    defaultConfig {
        applicationId = if (watch6Bg.get()) "cool.bitty.watch.watch6bg" else if (watch6Cn.get()) "cool.bitty.watch.watch6cn" else if (watch6Test.get()) "cool.bitty.watch.watch6test" else "cool.bitty.watch"
        minSdk = 34 // Wear OS 5
        targetSdk = 36
        versionCode = 101
        versionName = "1.0.1"
        if (watch6Cn.get()) { versionCode = 102; versionName = "1.0.1-cn.1" }
        if (watch6Bg.get()) { versionCode = 103; versionName = "1.0.1-cn.2" }
        // watches are ARM; the wake words' native libraries come for every ABI otherwise
        ndk { abiFilters += listOf("armeabi-v7a", "arm64-v8a") }
    }

    // Releases are signed with the project's release key (the release
    // workflow gives its keystore in BITTY_KEYSTORE); a build without it is
    // signed with this computer's debug key, which installs over itself only.
    val releaseKeystore = System.getenv("BITTY_KEYSTORE")
    signingConfigs {
        if (releaseKeystore != null) {
            create("release") {
                storeFile = file(releaseKeystore)
                storePassword = System.getenv("BITTY_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("BITTY_KEY_ALIAS")
                keyPassword = System.getenv("BITTY_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        // and the emulator, for work on the screens
        debug { ndk { abiFilters += "x86_64" } }
        release {
            // Compose is slow unoptimized: this is the build to wear
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = signingConfigs.getByName(if (releaseKeystore != null) "release" else "debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_21
        targetCompatibility = JavaVersion.VERSION_21
    }

    buildFeatures {
        compose = true
    }

    lint {
        // a watch app: ChromeOS's x86_64 is no device of its
        disable += "ChromeOsAbiSupport"
    }

    androidResources {
        // the models stored as they are: each load maps one from the APK
        // instead of inflating it into memory first (the voice print's is 29 MB)
        noCompress += "onnx"
    }

    packaging {
        jniLibs {
            // sherpa-onnx's C and C++ APIs: its JNI library needs only onnxruntime
            excludes += listOf("**/libsherpa-onnx-c-api.so", "**/libsherpa-onnx-cxx-api.so")
            // compressed in the APK, a third of its size, and unpacked once on install
            useLegacyPackaging = true
        }
    }
}

kotlin {
    jvmToolchain(21)
}

dependencies {
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.wear.compose.foundation)
    implementation(libs.wear.compose.material3)
    implementation(libs.wear)
    implementation(libs.wear.ongoing)
    implementation(libs.wear.tiles)
    implementation(libs.wear.protolayout)
    implementation(libs.wear.protolayout.material3)
    implementation(libs.wear.complications.data.source)
    implementation(libs.androidx.concurrent.futures)
    // the Wear libraries bring an old one, which breaks activity results
    implementation(libs.androidx.fragment)
    // Web Push through UnifiedPush, with Google Play services as the distributor
    implementation(libs.unifiedpush.connector)
    implementation(libs.unifiedpush.embedded.fcm.distributor)
    implementation(libs.androidx.work)
    implementation(libs.kotlinx.coroutines.android)
    implementation(libs.kotlinx.serialization.json)
    implementation(libs.okhttp)
    implementation(libs.android.vad.webrtc)
    implementation(libs.sherpa.onnx)
    implementation(libs.okhttp.sse)

    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.okhttp.mockwebserver)
}

/**
 * The launcher icon, made from the exported face so it never goes stale: the
 * idle face's first frame, the round one that fills the watch's screen, each
 * pixel an LED with a dark gap around it, as the app and the site show it,
 * and nothing outside its circle.
 */
abstract class LauncherIcon : DefaultTask() {
    @get:InputFile
    abstract val manifest: RegularFileProperty

    @get:InputFile
    abstract val sheet: RegularFileProperty

    @get:OutputDirectory
    abstract val outputDir: DirectoryProperty

    @TaskAction
    fun write() {
        @Suppress("UNCHECKED_CAST")
        val face = groovy.json.JsonSlurper().parse(manifest.get().asFile) as Map<String, Any>
        check(face["round"] == true) { "the watch's icon needs the round export (bitty-face-export --round)" }
        val cells = face.getValue("size") as Int
        val frame = ImageIO.read(sheet.get().asFile).getSubimage(0, 0, cells, cells)
        // LEDs big enough for their gaps to show once the launcher shrinks the icon
        val led = 8
        val side = cells * led
        val gap = led * 0.14
        val icon = BufferedImage(side, side, BufferedImage.TYPE_INT_ARGB)
        val g = icon.createGraphics()
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON)
        g.clip = Ellipse2D.Double(0.0, 0.0, side.toDouble(), side.toDouble())
        g.color = Color.BLACK
        g.fillRect(0, 0, side, side)
        for (y in 0 until cells) {
            for (x in 0 until cells) {
                g.color = Color(frame.getRGB(x, y))
                g.fill(
                    RoundRectangle2D.Double(
                        x * led + gap / 2, y * led + gap / 2, led - gap, led - gap, gap * 2, gap * 2,
                    ),
                )
            }
        }
        g.dispose()
        outputDir.get().asFile.deleteRecursively() // icons of other densities from before
        val dir = outputDir.get().dir("mipmap-xxxhdpi").asFile.apply { mkdirs() }
        ImageIO.write(icon, "png", dir.resolve("ic_launcher.png"))
    }
}

val launcherIcon = tasks.register<LauncherIcon>("launcherIcon") {
    manifest.set(layout.projectDirectory.file("src/main/assets/face/face.json"))
    sheet.set(layout.projectDirectory.file("src/main/assets/face/idle.png"))
}

androidComponents {
    onVariants { variant ->
        variant.sources.res?.addGeneratedSourceDirectory(launcherIcon, LauncherIcon::outputDir)
    }
}
