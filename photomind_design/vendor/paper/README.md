# Paper Shaders

[Paper Shaders](https://github.com/paper-design/shaders), package `@paper-design/shaders@0.0.84`, is distributed under the [Apache 2.0 license](LICENSE). See [NOTICE](NOTICE) for attribution. PhotoMind Design bundles and minifies the upstream module into an IIFE named `Paper` for offline use. No npm installation is needed at render time.

To rebuild in a separate directory with Node.js, run

```sh
npm install --ignore-scripts --save-exact @paper-design/shaders@0.0.84 esbuild@0.28.2
node -e 'require("esbuild").buildSync({entryPoints:["@paper-design/shaders"],outfile:"paper.js",bundle:true,minify:true,globalName:"Paper",format:"iife"})'
```

Verify the application, license and notice before upgrading. SHA-256 of the current bundle is `f09568884e57e38d365999d9a9b0cbdc73ca16e60d242362b8da4f1c4ee9deb8`.
