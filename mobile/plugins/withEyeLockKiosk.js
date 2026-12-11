const fs = require("fs");
const path = require("path");
const { withAndroidManifest, withDangerousMod, withMainApplication } = require("expo/config-plugins");

const KIOSK_PACKAGE_IMPORT = "import com.eyelock.studyguard.kiosk.EyeLockKioskPackage";

function configureNetworkSecurity(config) {
  return withAndroidManifest(config, (modConfig) => {
    const app = modConfig.modResults.manifest.application?.[0];
    if (app && app.$) {
      app.$["android:usesCleartextTraffic"] = "false";
      app.$["android:networkSecurityConfig"] = "@xml/network_security_config";
    }
    return modConfig;
  });
}

function copyKioskKotlinFiles(config) {
  return withDangerousMod(config, [
    "android",
    async (modConfig) => {
      const projectRoot = modConfig.modRequest.projectRoot;
      const srcDir = path.join(
        projectRoot,
        "modules",
        "eyelock-kiosk",
        "android",
        "src",
        "main",
        "java",
        "com",
        "eyelock",
        "studyguard",
        "kiosk"
      );
      const destDir = path.join(
        modConfig.modRequest.platformProjectRoot,
        "app",
        "src",
        "main",
        "java",
        "com",
        "eyelock",
        "studyguard",
        "kiosk"
      );
      fs.mkdirSync(destDir, { recursive: true });
      for (const file of ["EyeLockKioskModule.kt", "EyeLockKioskPackage.kt", "EyeLockVisionModule.kt"]) {
        const srcPath = path.join(srcDir, file);
        if (fs.existsSync(srcPath)) {
          fs.copyFileSync(srcPath, path.join(destDir, file));
        }
      }
      const rootGoogleServices = path.join(projectRoot, "google-services.json");
      const androidGoogleServices = path.join(
        modConfig.modRequest.platformProjectRoot,
        "app",
        "google-services.json"
      );
      if (fs.existsSync(rootGoogleServices)) {
        fs.copyFileSync(rootGoogleServices, androidGoogleServices);
      }
      return modConfig;
    },
  ]);
}

function registerKioskPackageInMainApplication(config) {
  return withMainApplication(config, (modConfig) => {
    let contents = modConfig.modResults.contents;
    if (!contents.includes(KIOSK_PACKAGE_IMPORT)) {
      contents = contents.replace(
        /^(package\s+[^\r\n]+)/m,
        `$1\n\n${KIOSK_PACKAGE_IMPORT}`
      );
    }
    if (!contents.includes("EyeLockKioskPackage()")) {
      if (/PackageList\(this\)\.packages\.apply\s*\{/.test(contents)) {
        contents = contents.replace(
          /PackageList\(this\)\.packages\.apply\s*\{/,
          "PackageList(this).packages.apply {\n              add(EyeLockKioskPackage())"
        );
      } else {
        contents = contents.replace(
          /return\s+packages\b/,
          "packages.add(EyeLockKioskPackage())\n            return packages"
        );
      }
    }
    modConfig.modResults.contents = contents;
    return modConfig;
  });
}

module.exports = function withEyeLockKiosk(config) {
  config = configureNetworkSecurity(config);
  config = copyKioskKotlinFiles(config);
  config = registerKioskPackageInMainApplication(config);
  return config;
};
