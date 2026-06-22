plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.rvc.inject.lsposed"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.rvc.inject.lsposed"
        minSdk = 27
        targetSdk = 34
        versionCode = 1
        versionName = "0.1.0"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }

    externalNativeBuild {
        cmake {
            path = file("src/main/jni/CMakeLists.txt")
        }
    }
    ndkVersion = "25.2.9519653"
}

dependencies {
    implementation(project(":inject-common"))
    compileOnly("de.robv.android.xposed:api:82")
}
