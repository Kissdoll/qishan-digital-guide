// AppSecret、千问API密钥只能放服务器，禁止写入本目录。
module.exports = {
  mode: "demo", // 联调改为 live；正式版禁止使用 demo。
  apiBase: "", // 例如 https://guide.example.com/mini-api（不带结尾斜杠）。
  allowLocalHttp: false, // 仅开发版联调可显式开启；正式版始终要求HTTPS。
  operatorName: "", // 上线前填写实际运营主体。
  privacyContact: "", // 上线前填写用户隐私事务联系邮箱。
};
