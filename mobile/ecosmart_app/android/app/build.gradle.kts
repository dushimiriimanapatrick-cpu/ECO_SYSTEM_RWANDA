plugins {
    id("com.android.application")
    id("kotlin-android")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// Plain-HTTP access to a local server (phone on the same Wi-Fi as the computer).
// Debug/profile builds always allow it; release builds only when this is true.
// Set ecosmart.allowCleartextHttp=false in gradle.properties for a production (HTTPS) release.
val allowCleartextHttp = (project.findProperty("ecosmart.allowCleartextHttp") as String?)?.toBoolean() ?: false

android {
    namespace = "rw.ecosmart.ecosmart_app"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = JavaVersion.VERSION_17.toString()
    }

    defaultConfig {
        // TODO: Specify your own unique Application ID (https://developer.android.com/studio/build/application-id.html).
        applicationId = "rw.ecosmart.ecosmart_app"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = maxOf(flutter.minSdkVersion, 23)  // camera scanner + Firebase
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
        manifestPlaceholders["networkSecurityConfig"] = "@xml/network_security_config_dev"
    }

    buildTypes {
        release {
            // TODO: Add your own signing config for the release build.
            // Signing with the debug keys for now, so `flutter run --release` works.
            signingConfig = signingConfigs.getByName("debug")
            manifestPlaceholders["networkSecurityConfig"] =
                if (allowCleartextHttp) "@xml/network_security_config_dev" else "@xml/network_security_config"
        }
    }
}

flutter {
    source = "../.."
}
