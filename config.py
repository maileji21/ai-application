"""
配置：key从环境变量读，其余是常量。换服务商只改这个文件
"""
import os

LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = "glm-4-flash"