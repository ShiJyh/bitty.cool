pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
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
