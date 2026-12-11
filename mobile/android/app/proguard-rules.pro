# react-native-reanimated & TurboModule bridge
-keep class com.swmansion.reanimated.** { *; }
-keep class com.facebook.react.turbomodule.** { *; }
-keepclassmembers class * {
    @com.facebook.react.bridge.ReactMethod <methods>;
}

# EyeLock native Kiosk & MediaPipe Vision modules
-keep class com.eyelock.studyguard.** { *; }
-keep class com.google.mediapipe.** { *; }
-dontwarn com.google.mediapipe.**

# Expo modules autolinked packages
-keep class expo.modules.** { *; }
-dontwarn expo.modules.**
