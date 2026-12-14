"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useTheme } from "@/context/ThemeContext";
import { apiRequest, getToken, setToken } from "@/lib/api";
import {
  signInVerifiedFirebaseStudent,
  signOutFirebaseStudent,
} from "@/lib/firebase";
import { signInWithBrowserPasskey } from "@/lib/webauthn";
import {
  AuthTokenResponse,
  FirebaseVerifyResponse,
  StudentOtpPendingResponse,
  User,
  UserRole,
} from "@/types/api";

export interface StudentRegistrationInput {
  email: string;
  password: string;
  full_name: string;
  education_level: string;
  curriculum: string;
  course: string;
}

interface AuthContextValue {
  user: User | null;
  loading: boolean;
  refreshUser: () => Promise<User | null>;
  loginStudent: (email: string, password: string) => Promise<void>;
  registerStudent: (payload: StudentRegistrationInput) => Promise<StudentOtpPendingResponse>;
  verifyStudentRegistrationOtp: (
    email: string,
    code: string,
    password: string
  ) => Promise<AuthTokenResponse>;
  resendStudentVerification: (email: string) => Promise<StudentOtpPendingResponse>;
  loginParent: (email: string, password: string) => Promise<void>;
  registerParent: (payload: {
    email: string;
    password: string;
    full_name: string;
    student_link_code?: string;
    relationship_label?: string;
  }) => Promise<void>;
  loginWithPasskey: (role: UserRole, email?: string) => Promise<void>;
  forgotPasswordRequestOtp: (email: string) => Promise<StudentOtpPendingResponse>;
  forgotPasswordReset: (
    email: string,
    code: string,
    newPassword: string
  ) => Promise<{ message: string }>;
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>;
  logoutAllDevices: () => Promise<{ message?: string }>;
  deleteAccount: (password: string, confirmation: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const { applyAccountTheme } = useTheme();

  const refreshUser = useCallback(async () => {
    const token = getToken();
    if (!token) {
      setUser(null);
      setLoading(false);
      return null;
    }
    try {
      const me = await apiRequest<User>("/auth/me");
      setUser(me);
      applyAccountTheme(me.theme_preference);
      return me;
    } catch {
      setToken(null);
      setUser(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, [applyAccountTheme]);

  useEffect(() => {
    refreshUser();
  }, [refreshUser]);

  const handleAuth = useCallback(
    (res: AuthTokenResponse) => {
      setToken(res.access_token);
      setUser(res.user);
      applyAccountTheme(res.user.theme_preference);
    },
    [applyAccountTheme]
  );

  const loginStudent = async (email: string, password: string) => {
    let idToken: string;
    try {
      idToken = await signInVerifiedFirebaseStudent(email, password);
    } catch {
      // Keep verified accounts usable when a legacy backend password reset changed credentials.
      const legacySession = await apiRequest<AuthTokenResponse>("/auth/student/login", {
        method: "POST",
        body: { email, password },
        auth: false,
      });
      handleAuth(legacySession);
      return;
    }
    let res: FirebaseVerifyResponse;
    try {
      res = await apiRequest<FirebaseVerifyResponse>("/auth/firebase/verify", {
        method: "POST",
        body: { id_token: idToken },
        auth: false,
      });
    } catch (error) {
      await signOutFirebaseStudent();
      throw error;
    }
    if (!res.access_token || !res.linked_user || res.linked_user.role !== "student") {
      await signOutFirebaseStudent();
      throw new Error("No matching student profile was found. Please register your account first.");
    }
    handleAuth({
      access_token: res.access_token,
      token_type: res.token_type,
      user: res.linked_user,
    });
  };

  const registerStudent = async (payload: StudentRegistrationInput) => {
    return apiRequest<StudentOtpPendingResponse>("/auth/student/register/request-otp", {
      method: "POST",
      body: payload,
      auth: false,
    });
  };

  const verifyStudentRegistrationOtp = async (email: string, code: string, password: string) => {
    return apiRequest<AuthTokenResponse>("/auth/student/register/verify-otp", {
      method: "POST",
      body: { email, code, password },
      auth: false,
    });
  };

  const resendStudentVerification = async (email: string) => {
    return apiRequest<StudentOtpPendingResponse>("/auth/student/register/resend-otp", {
      method: "POST",
      body: { email },
      auth: false,
    });
  };

  const loginParent = async (email: string, password: string) => {
    const res = await apiRequest<AuthTokenResponse>("/auth/parent/login", {
      method: "POST",
      body: { email, password },
      auth: false,
    });
    handleAuth(res);
  };

  const registerParent = async (payload: {
    email: string;
    password: string;
    full_name: string;
    student_link_code?: string;
    relationship_label?: string;
  }) => {
    const res = await apiRequest<AuthTokenResponse>("/auth/parent/register", {
      method: "POST",
      body: payload,
      auth: false,
    });
    handleAuth(res);
  };

  const loginWithPasskey = async (role: UserRole, email?: string) => {
    const res = await signInWithBrowserPasskey({ role, email });
    handleAuth(res);
  };

  const forgotPasswordRequestOtp = async (email: string) => {
    return apiRequest<StudentOtpPendingResponse>("/auth/forgot-password/request-otp", {
      method: "POST",
      body: { email },
      auth: false,
    });
  };

  const forgotPasswordReset = async (
    email: string,
    code: string,
    newPassword: string
  ) => {
    return apiRequest<{ message: string }>("/auth/forgot-password/reset", {
      method: "POST",
      body: { email, code, new_password: newPassword },
      auth: false,
    });
  };

  const changePassword = async (currentPassword: string, newPassword: string) => {
    const res = await apiRequest<AuthTokenResponse>("/auth/change-password", {
      method: "POST",
      body: { current_password: currentPassword, new_password: newPassword },
    });
    handleAuth(res);
  };

  const logoutAllDevices = async () => {
    const res = await apiRequest<{ message?: string }>("/auth/logout-all", {
      method: "POST",
    });
    setToken(null);
    setUser(null);
    return res;
  };

  const deleteAccount = async (password: string, confirmation: string) => {
    await apiRequest("/auth/account/delete", {
      method: "POST",
      body: { password, confirmation },
    });
    setToken(null);
    setUser(null);
  };

  const logout = () => {
    setToken(null);
    setUser(null);
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        refreshUser,
        loginStudent,
        registerStudent,
        verifyStudentRegistrationOtp,
        resendStudentVerification,
        loginParent,
        registerParent,
        loginWithPasskey,
        forgotPasswordRequestOtp,
        forgotPasswordReset,
        changePassword,
        logoutAllDevices,
        deleteAccount,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

export function useRequireRole(requiredRole: UserRole) {
  const { user, loading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (loading) return;
    if (!user) {
      router.replace(requiredRole === "student" ? "/auth/student" : "/auth/parent");
      return;
    }
    if (user.role !== requiredRole) {
      router.replace(user.role === "student" ? "/student" : "/parent");
    }
  }, [loading, requiredRole, router, user]);

  return {
    user: user && user.role === requiredRole ? user : null,
    checkingAuth: loading || !user || user.role !== requiredRole,
  };
}
