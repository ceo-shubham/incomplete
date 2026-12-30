const path = require("path");
const { rcedit } = require("rcedit");

exports.default = async function afterPack(context) {
  if (context.electronPlatformName !== "win32") return;
  const exeName = `${context.packager.appInfo.productFilename}.exe`;
  const exePath = path.join(context.appOutDir, exeName);
  const iconPath = path.join(context.packager.projectDir, "assets", "icon.ico");
  await rcedit(exePath, {
    icon: iconPath,
    "version-string": {
      CompanyName: "ZENSTRO (zenstro.in)",
      FileDescription: "ZENSTRO Voice Studio — Local OmniVoice GPU",
      ProductName: "ZENSTRO Voice Studio",
    },
  });
};
