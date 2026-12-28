const { withDangerousMod, withXcodeProject } = require('@expo/config-plugins');
const fs = require('fs');
const path = require('path');

// Expo SDK 54 modules require iOS 15.5, but the generated app target
// defaults to 15.1 and some pods (ReachabilitySwift) declare iOS 12,
// which current Xcode rejects. Raise app and pod targets to 15.5.
function withPodfile(config) {
  return withDangerousMod(config, [
    'ios',
    async (cfg) => {
      const podfile = path.join(cfg.modRequest.platformProjectRoot, 'Podfile');
      let contents = fs.readFileSync(podfile, 'utf8');
      contents = contents.replace(
        /platform :ios, ['"][^'"]+['"]/,
        "platform :ios, '15.5'",
      );
      const snippet = `
    installer.pods_project.targets.each do |target|
      target.build_configurations.each do |build_config|
        if build_config.build_settings['IPHONEOS_DEPLOYMENT_TARGET'].to_f < 15.5
          build_config.build_settings['IPHONEOS_DEPLOYMENT_TARGET'] = '15.5'
        end
      end
    end
`;
      if (!contents.includes("IPHONEOS_DEPLOYMENT_TARGET'] = '15.5'")) {
        contents = contents.replace(
          /(post_install do \|installer\|)/,
          `$1${snippet}`,
        );
      }
      fs.writeFileSync(podfile, contents);
      return cfg;
    },
  ]);
}

function withAppTarget(config) {
  return withXcodeProject(config, (cfg) => {
    const project = cfg.modResults;
    const configurations = project.pbxXCBuildConfigurationSection();
    for (const key of Object.keys(configurations)) {
      const buildSettings = configurations[key].buildSettings;
      if (buildSettings && buildSettings.IPHONEOS_DEPLOYMENT_TARGET) {
        buildSettings.IPHONEOS_DEPLOYMENT_TARGET = '15.5';
      }
    }
    return cfg;
  });
}

module.exports = function withIosDeploymentTarget(config) {
  return withAppTarget(withPodfile(config));
};
