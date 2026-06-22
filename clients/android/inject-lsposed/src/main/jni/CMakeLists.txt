cmake_minimum_required(VERSION 3.22.1)
project(rvc_native_hook)

add_library(rvc_native_hook SHARED native_hook.cpp)

find_library(log-lib log)
target_link_libraries(rvc_native_hook ${log-lib})
