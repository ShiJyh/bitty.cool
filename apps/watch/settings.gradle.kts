pluginManagement {
    repositories {
        mavenCentral()
        google()
        gradlePluginPortal()
    }
    // The published Compose marker points to this same official Maven module.
    // Resolve it directly when the marker repository is transiently unavailable.
    resolutionStrategy {
        eachPlugin {
            if (requested.id.id == "org.jetbrains.kotlin.plugin.compose") {
                useModule("org.jetbrains.kotlin:compose-compiler-gradle-plugin:${requested.version}")
            }
        }
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
        // WebRTC's voice detector (android-vad) and sherpa-onnx (the wake words) are
        // published only there, sherpa-onnx as its own release's AAR; nothing else comes from it
        maven("https://jitpack.io") {
            content {
                includeGroup("com.github.gkonovalov.android-vad")
                includeGroup("com.github.k2-fsa.sherpa-onnx")
            }
        }
    }
}

rootProject.name = "bitty-watch"
include(":app")
