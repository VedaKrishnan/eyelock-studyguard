import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { ApiError, apiRequest, getStoredToken, hydrateApiBaseUrl, setStoredToken } from "@/api/client";
import {
  authenticateWithBiometrics,
  clearBiometricLogin,
  updateBiometricStoredToken,
} from "@/services/biometrics";
import {
  resendFirebaseStudentVerification,
  signInVerifiedFirebaseStudent,
  signOutFirebaseSession,
  syncFirebaseSessionOnLogin,
} from "@/services/firebase";
import {
  registerMobilePushToken,
  subscribeToPushTokenRefresh,
  unregisterMobilePushToken,
} from "@/services/notifications";
import {
  AuthTokenResponse,
  FirebaseVerifyResponse,
  StudentOtpPendingResponse,
  User,
  UserRole,
} from "@/types/api";

const CACHED_USER_KEY = "@eyelock_cached_user";

interface AuthContextValue {
  user: User | null;
  loading: boolean;
  loginStudent: (email: string, password: string) => Promise<void>;
  registerStudent: (payload: {
    email: string;
    password: string;
    full_name: string;
    education_level: string;
    curriculum: string;
    course: string;
  }) => Promise<StudentOtpPendingResponse>;
  verifyStudentRegistrationOtp: (email: string, code: string, password: string) => Promise<void>;
  resendStudentRegistrationOtp: (email: string) => Promise<StudentOtpPendingResponse>;
  resendStudentVerification: (email: string, password: string) => Promise<void>;
  loginParent: (email: string, password: string) => Promise<void>;
  registerParent: (payload: {
    email: string;
    password: string;
    full_name: string;
    student_link_code?: string;
    relationship_label?: string;
  }) => Promise<void>;
  loginWithBiometrics: (role: UserRole) => Promise<void>;
  requestForgotPasswordOtp: (email: string) => Promise<StudentOtpPendingResponse>;
  resetPasswordWithOtp: (email: string, code: string, newPassword: string) => Promise<string>;
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>;
  logoutAllDevices: () => Promise<void>;
  deleteAccount: (password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const unsubscribeRefresh = subscribeToPushTokenRefresh();
    let mounted = true;
    (async () => {
      let hydratedFromCache = false;
      try {
        const [, token, cachedRaw] = await Promise.all([
          hydrateApiBaseUrl(),
          getStoredToken(),
          AsyncStorage.getItem(CACHED_USER_KEY).catch(() => null),
        ]);
        if (!mounted) return;
        if (!token) {
          setLoading(false);
          return;
        }
        if (cachedRaw) {
          try {
            const parsed = JSON.parse(cachedRaw) as User;
            setUser(parsed);
            hydratedFromCache = true;
            setLoading(false);
          } catch {
            // Fall through to live /auth/me validation
          }
        }
        try {
          const me = await apiRequest<User>("/auth/me", { timeoutMs: 8000 });
          if (!mounted) return;
          setUser(me);
          await AsyncStorage.setItem(CACHED_USER_KEY, JSON.stringify(me));
          registerMobilePushToken(false).catch(() => {});
        } catch (err: any) {
          if (!mounted) return;
          // Preserve offline session if network is temporarily unreachable; clear only on 401/403
          if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
            await setStoredToken(null);
            await AsyncStorage.removeItem(CACHED_USER_KEY);
            await clearBiometricLogin();
            setUser(null);
          }
        }
      } catch {
        if (mounted && !hydratedFromCache) setUser(null);
      } finally {
        if (mounted && !hydratedFromCache) setLoading(false);
      }
    })();
    return () => {
      mounted = false;
      unsubscribeRefresh();
    };
  }, []);

  const handleAuthResponse = useCallback(async (res: AuthTokenResponse) => {
    await setStoredToken(res.access_token);
    await AsyncStorage.setItem(CACHED_USER_KEY, JSON.stringify(res.user));
    await updateBiometricStoredToken(res.access_token).catch(() => {});
    setUser(res.user);
  }, []);

  const loginStudent = useCallback(
    async (email: string, password: string) => {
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
        await handleAuthResponse(legacySession);
        registerMobilePushToken(true).catch(() => {});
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
        await signOutFirebaseSession();
        throw error;
      }
      if (!res.access_token || !res.linked_user || res.linked_user.role !== "student") {
        await signOutFirebaseSession();
        throw new Error("No matching student profile was found. Please register your account first.");
      }
      await handleAuthResponse({
        access_token: res.access_token,
        token_type: res.token_type,
        user: res.linked_user,
      });
      registerMobilePushToken(true).catch(() => {});
    },
    [handleAuthResponse]
  );

  const registerStudent = useCallback(
    async (payload: {
      email: string;
      password: string;
      full_name: string;
      education_level: string;
      curriculum: string;
      course: string;
    }) => {
      return apiRequest<StudentOtpPendingResponse>("/auth/student/register/request-otp", {
        method: "POST",
        body: payload,
        auth: false,
      });
    },
    []
  );

  const verifyStudentRegistrationOtp = useCallback(
    async (email: string, code: string, password: string) => {
      const res = await apiRequest<AuthTokenResponse>("/auth/student/register/verify-otp", {
        method: "POST",
        body: { email, code, password },
        auth: false,
      });
      await handleAuthResponse(res);
      registerMobilePushToken(true).catch(() => {});
    },
    [handleAuthResponse]
  );

  const resendStudentRegistrationOtp = useCallback((email: string) => {
    return apiRequest<StudentOtpPendingResponse>("/auth/student/register/resend-otp", {
      method: "POST",
      body: { email },
      auth: false,
    });
  }, []);

  const resendStudentVerification = useCallback(
    (email: string, password: string) => resendFirebaseStudentVerification(email, password),
    []
  );

  const loginParent = useCallback(
    async (email: string, password: string) => {
      const res = await apiRequest<AuthTokenResponse>("/auth/parent/login", {
        method: "POST",
        body: { email, password },
        auth: false,
      });
      await handleAuthResponse(res);
      registerMobilePushToken(true).catch(() => {});
      syncFirebaseSessionOnLogin(email, password, false).catch(() => {});
    },
    [handleAuthResponse]
  );

  const registerParent = useCallback(
    async (payload: {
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
      await handleAuthResponse(res);
      registerMobilePushToken(true).catch(() => {});
      syncFirebaseSessionOnLogin(payload.email, payload.password, true).catch(() => {});
    },
    [handleAuthResponse]
  );

  const loginWithBiometrics = useCallback(async (role: UserRole) => {
    const outcome = await authenticateWithBiometrics(role);
    if (!outcome.token) {
      throw new Error(outcome.error || "Biometric sign-in canceled or unavailable.");
    }
    await setStoredToken(outcome.token);
    try {
      const me = await apiRequest<User>("/auth/me", { timeoutMs: 8000 });
      if (me.role !== role) {
        await setStoredToken(null);
        throw new Error(`Saved biometric session belongs to ${me.role}, not ${role}.`);
      }
      await AsyncStorage.setItem(CACHED_USER_KEY, JSON.stringify(me));
      setUser(me);
    } catch (err: any) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        await setStoredToken(null);
        await clearBiometricLogin();
        throw new Error("Saved session expired or revoked. Please sign in with your password.");
      }
      throw err;
    }
  }, []);

  const requestForgotPasswordOtp = useCallback(async (email: string) => {
    return apiRequest<StudentOtpPendingResponse>("/auth/forgot-password/request-otp", {
      method: "POST",
      body: { email },
      auth: false,
    });
  }, []);

  const resetPasswordWithOtp = useCallback(async (email: string, code: string, newPassword: string) => {
    const res = await apiRequest<{ status: string; message: string }>("/auth/forgot-password/reset", {
      method: "POST",
      body: { email, code, new_password: newPassword },
      auth: false,
    });
    await clearBiometricLogin();
    return res.message;
  }, []);

  const changePassword = useCallback(
    async (currentPassword: string, newPassword: string) => {
      const res = await apiRequest<AuthTokenResponse>("/auth/change-password", {
        method: "POST",
        body: { current_password: currentPassword, new_password: newPassword },
      });
      await handleAuthResponse(res);
    },
    [handleAuthResponse]
  );

  const logout = useCallback(async () => {
    await unregisterMobilePushToken();
    await signOutFirebaseSession();
    await setStoredToken(null);
    await AsyncStorage.removeItem(CACHED_USER_KEY).catch(() => {});
    setUser(null);
  }, []);

  const logoutAllDevices = useCallback(async () => {
    await apiRequest("/auth/logout-all", { method: "POST" });
    await signOutFirebaseSession();
    await clearBiometricLogin();
    await setStoredToken(null);
    await AsyncStorage.removeItem(CACHED_USER_KEY).catch(() => {});
    setUser(null);
  }, []);

  const deleteAccount = useCallback(async (password: string) => {
    await apiRequest("/auth/account/delete", {
      method: "POST",
      body: { password, confirmation: "DELETE" },
    });
    await signOutFirebaseSession();
    await clearBiometricLogin();
    await setStoredToken(null);
    await AsyncStorage.removeItem(CACHED_USER_KEY).catch(() => {});
    setUser(null);
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      loading,
      loginStudent,
      registerStudent,
      verifyStudentRegistrationOtp,
      resendStudentRegistrationOtp,
      resendStudentVerification,
      loginParent,
      registerParent,
      loginWithBiometrics,
      requestForgotPasswordOtp,
      resetPasswordWithOtp,
      changePassword,
      logoutAllDevices,
      deleteAccount,
      logout,
    }),
    [
      user,
      loading,
      loginStudent,
      registerStudent,
      verifyStudentRegistrationOtp,
      resendStudentRegistrationOtp,
      resendStudentVerification,
      loginParent,
      registerParent,
      loginWithBiometrics,
      requestForgotPasswordOtp,
      resetPasswordWithOtp,
      changePassword,
      logoutAllDevices,
      deleteAccount,
      logout,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
