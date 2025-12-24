<template>
  <div class="auth-container">
    <div class="auth-content">
      <div class="auth-header">
        <el-button
          type="text"
          @click="goToRoleSelect"
          class="back-button"
        >
          <el-icon><ArrowLeft /></el-icon>
          返回角色选择
        </el-button>
        <h1>管理员通道</h1>
        <p>申请管理员账号进入后台控制台</p>
      </div>

      <el-form
        ref="registerFormRef"
        :model="registerForm"
        :rules="registerRules"
        label-width="100px"
        class="auth-form"
      >
        <el-form-item label="用户名" prop="username">
          <el-input
            v-model="registerForm.username"
            placeholder="请输入管理员用户名"
            size="large"
            :prefix-icon="User"
          />
        </el-form-item>
        <el-form-item label="显示名称" prop="display_name">
          <el-input
            v-model="registerForm.display_name"
            placeholder="后台显示名称，可选"
            size="large"
            :prefix-icon="Edit"
          />
        </el-form-item>
        <el-form-item label="联系电话" prop="phone">
          <el-input
            v-model="registerForm.phone"
            placeholder="可选，便于紧急联系"
            size="large"
            :prefix-icon="Phone"
          />
        </el-form-item>
        <el-form-item label="联系邮箱" prop="email">
          <el-input
            v-model="registerForm.email"
            placeholder="可选，用于通知"
            size="large"
            :prefix-icon="Message"
          />
        </el-form-item>
        <el-form-item label="管理员密钥" prop="secret_key">
          <el-input
            v-model="registerForm.secret_key"
            placeholder="请输入管理员注册密钥"
            size="large"
            :prefix-icon="Key"
            show-password
          />
        </el-form-item>
        <el-form-item label="登录密码" prop="password">
          <el-input
            v-model="registerForm.password"
            type="password"
            placeholder="至少6位"
            size="large"
            :prefix-icon="Lock"
            show-password
          />
        </el-form-item>
        <el-form-item label="确认密码" prop="confirmPassword">
          <el-input
            v-model="registerForm.confirmPassword"
            type="password"
            placeholder="请再次输入密码"
            size="large"
            :prefix-icon="Lock"
            show-password
          />
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            size="large"
            :loading="registerLoading"
            class="submit-button"
            @click="handleRegister"
          >
            注册
          </el-button>
        </el-form-item>
        <div class="auth-links">
          <span>已有管理员账号？</span>
          <el-button type="primary" link @click="goToLogin">
            返回登录
          </el-button>
        </div>
      </el-form>
    </div>
  </div>
</template>

<script>
import { ElMessage } from 'element-plus'
import {
  ArrowLeft,
  User,
  Lock,
  Phone,
  Message,
  Key,
  Edit
} from '@element-plus/icons-vue'
import { adminRegister as adminRegisterApi } from '@/api'

export default {
  name: 'AdminRegister',
  components: {
    ArrowLeft,
    User,
    Lock,
    Phone,
    Message,
    Key,
    Edit
  },
  data() {
    const validateConfirmPassword = (rule, value, callback) => {
      if (value !== this.registerForm.password) {
        callback(new Error('两次输入的密码不一致'))
      } else {
        callback()
      }
    }

    return {
      registerLoading: false,
      registerForm: {
        username: '',
        display_name: '',
        phone: '',
        email: '',
        secret_key: '',
        password: '',
        confirmPassword: ''
      },
      registerRules: {
        username: [
          { required: true, message: '请输入用户名', trigger: 'blur' },
          { min: 3, message: '用户名长度不能少于3位', trigger: 'blur' }
        ],
        password: [
          { required: true, message: '请输入密码', trigger: 'blur' },
          { min: 6, message: '密码长度至少6位', trigger: 'blur' }
        ],
        confirmPassword: [
          { required: true, message: '请再次输入密码', trigger: 'blur' },
          { validator: validateConfirmPassword, trigger: 'blur' }
        ],
        secret_key: [
          { required: true, message: '请输入管理员密钥', trigger: 'blur' }
        ],
        email: [
          { type: 'email', message: '邮箱格式不正确', trigger: 'blur' }
        ]
      }
    }
  },
  methods: {
    goToRoleSelect() {
      this.$router.push('/role-select')
    },
    goToLogin() {
      this.$router.push('/admin/login')
    },
    async handleRegister() {
      try {
        await this.$refs.registerFormRef.validate()
      } catch (error) {
        return
      }

      if (this.registerLoading) {
        return
      }

      this.registerLoading = true
      try {
        const payload = {
          username: this.registerForm.username,
          password: this.registerForm.password,
          display_name: this.registerForm.display_name,
          phone: this.registerForm.phone,
          email: this.registerForm.email,
          secret_key: this.registerForm.secret_key
        }
        const { data } = await adminRegisterApi(payload)
        if (data.success) {
          ElMessage.success('管理员注册成功，请登录')
          this.$router.push('/admin/login')
        } else {
          ElMessage.error(data.error || '注册失败')
        }
      } catch (err) {
        ElMessage.error(err?.message || '注册失败')
      } finally {
        this.registerLoading = false
      }
    }
  }
}
</script>

<style scoped>
.auth-container {
  min-height: 100vh;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
}

.auth-content {
  background: #ffffff;
  border-radius: 20px;
  padding: 40px;
  max-width: 560px;
  width: 100%;
  box-shadow: 0 20px 40px rgba(0, 0, 0, 0.12);
}

.auth-header {
  text-align: center;
  margin-bottom: 10px;
  position: relative;
}

.back-button {
  position: absolute;
  left: 0;
  top: 0;
  color: #7f8c8d;
  font-size: 1rem;
}

.back-button:hover {
  color: #667eea;
}

.auth-header h1 {
  font-size: 2rem;
  color: #2c3e50;
  margin-bottom: 10px;
  font-weight: 700;
}

.auth-header p {
  color: #7f8c8d;
}

.auth-form {
  margin-top: 20px;
}

.submit-button {
  width: 100%;
  padding: 15px;
  font-size: 1.1rem;
  border-radius: 10px;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  border: none;
}

.submit-button:hover {
  transform: translateY(-2px);
  box-shadow: 0 10px 20px rgba(102, 126, 234, 0.28);
}

.auth-links {
  margin-top: 20px;
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 6px;
  color: #7f8c8d;
}

::deep(.el-form-item) {
  margin-bottom: 20px;
}

::deep(.el-input__wrapper) {
  border-radius: 10px;
  padding: 12px 15px;
}

@media (max-width: 768px) {
  .auth-content {
    padding: 30px 22px;
  }

  .auth-header h1 {
    font-size: 1.6rem;
  }
}
</style>
