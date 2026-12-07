export default {experimental:{proxyClientMaxBodySize:'512mb'},async rewrites(){return [{source:'/api/:path*',destination:'http://api:8000/api/:path*'}]}};
