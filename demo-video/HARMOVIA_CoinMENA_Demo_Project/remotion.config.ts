import { Config } from '@remotion/cli/config';

// Every image, screenshot, report page and audio file lives in ../assets (one place to replace assets).
Config.setPublicDir('../assets');
Config.setEntryPoint('src/index.ts');
Config.setVideoImageFormat('jpeg');
Config.setJpegQuality(92);
Config.setCodec('h264');
Config.setCrf(18);
Config.setPixelFormat('yuv420p');
// Optional: use a Chromium already on the machine instead of Remotion's download.
if (process.env.REMOTION_BROWSER) Config.setBrowserExecutable(process.env.REMOTION_BROWSER);
