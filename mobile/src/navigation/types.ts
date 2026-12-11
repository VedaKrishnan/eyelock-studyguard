import { LockTaskMode } from "../../modules/eyelock-kiosk/src";
import { StudySession } from "@/types/api";

export type AuthStackParamList = {
  RoleSelect: undefined;
  StudentAuth: undefined;
  ParentAuth: undefined;
};

export type StudentTabParamList = {
  Home: undefined;
  ExamPlanner: undefined;
  Quiz: undefined;
  AIChat: undefined;
  Performance: undefined;
  Profile: undefined;
};

export type StudentStackParamList = {
  StudentTabs: undefined;
  StudySetup: undefined;
  ActiveStudySession: {
    session: StudySession;
    cameraGranted: boolean;
    micGranted: boolean;
    lockMode: LockTaskMode;
    lockNote: string;
    enforcePinning?: boolean;
    alertSoundEnabled?: boolean;
    alertVolume?: number;
    minDistractionSeconds?: number;
    minNoFaceSeconds?: number;
    cooldownSeconds?: number;
    startupTiming?: {
      tappedAt: number;
      permissionsMs: number;
      sessionApiMs: number;
    };
  };
  GazeCalibration: {
    returnToSetup?: boolean;
  } | undefined;
  StudySessionSummary: {
    session: StudySession;
    queuedOffline?: boolean;
  };
  Quiz: {
    session?: StudySession;
    sessionId?: string;
    quizId?: string;
  } | undefined;
  PrivacyDashboard: undefined;
  AccountSecurity: undefined;
};

export type ParentStackParamList = {
  ParentDashboard: undefined;
  StudentReportDetail: {
    studentId: string;
    studentName: string;
  };
  AccountSecurity: undefined;
};
