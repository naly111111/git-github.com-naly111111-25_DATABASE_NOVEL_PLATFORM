const { defineConfig } = require('@vue/cli-service')

module.exports = defineConfig({
  transpileDependencies: true,
  devServer: {
    port: 8080,
    open: true,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        pathRewrite: {
          '^/api': '/api'
        }
      }
    }
  },
  publicPath: process.env.NODE_ENV === 'production' ? '/novel-platform/' : '/',
  outputDir: 'dist',
  assetsDir: 'static',

  productionSourceMap: process.env.NODE_ENV === 'development',
  lintOnSave: false, // 关闭ESLint检查，避免编译时错误
  configureWebpack: {
    devtool: 'source-map',
    cache: false,
    output: {
      devtoolModuleFilenameTemplate: '[absolute-resource-path]'
    }
  },
  chainWebpack: config => {
    if (process.env.NODE_ENV === 'development') {
      config.optimization.minimize(false);
    }
  },
  // 启用 source maps
  css: {
    sourceMap: process.env.NODE_ENV === 'development'
  }
})